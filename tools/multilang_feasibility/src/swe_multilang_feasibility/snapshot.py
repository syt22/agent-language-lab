import csv,hashlib,json,subprocess,time
from pathlib import Path
from .io import sha256_file,load_json,write_json

REQUIRED_CASE=('task_record.json','problem_statement.md','hints_text.md','gold.patch','test.patch','eval_script.sh','patch_files.json','environment.json','file_inventory.jsonl','directory_tree.txt')

def _verify_case(case,iid,expected):
    mpath=case/'collection_manifest.json'
    if not mpath.exists(): return False,'collection_manifest missing'
    m=load_json(mpath); before=sha256_file(mpath)
    if m.get('collection_status')!='complete': return False,'collection_status is not complete'
    envp=case/'environment.json'; env=load_json(envp) if envp.exists() else {}
    if env.get('base_verification_status')!='matched': return False,'Base commit not matched'
    if env.get('inventory_status')!='complete': return False,'file inventory incomplete'
    if not env.get('image_id'): return False,'exact image ID missing'
    try:
        inspect=subprocess.run(['docker','image','inspect',env['image_id']],capture_output=True,text=True,timeout=20)
    except Exception as e: return False,f'image inspect failed: {type(e).__name__}'
    if inspect.returncode: return False,'exact image ID unavailable locally'
    rec=load_json(case/'task_record.json')
    if rec.get('instance_id')!=iid: return False,'task_record instance_id mismatch'
    if rec.get('base_commit')!=expected.get('base_commit') or env.get('head')!=expected.get('base_commit'): return False,'Base commit provenance mismatch'
    if rec.get('image')!=expected.get('image') or env.get('image_ref')!=expected.get('image'): return False,'image reference mismatch'
    for name in REQUIRED_CASE:
        p=case/name
        if not p.is_file(): return False,f'missing {name}'
        if name in m.get('artifacts',{}):
            spec=m['artifacts'][name]
            if p.stat().st_size!=spec.get('size_bytes') or sha256_file(p)!=spec.get('sha256'): return False,f'hash mismatch: {name}'
    after=sha256_file(mpath)
    if before!=after: return False,'collection manifest changed during snapshot check'
    return True,{'manifest_sha256':before,'environment':env,'task_record_sha256':sha256_file(case/'task_record.json')}

def build_snapshot(cfg,run_dir,run_id=None,limit_ready=None,instance_ids=None):
    project=Path(cfg['project_dir']).resolve(); run=Path(run_dir).resolve()
    materials_root=Path(cfg.get('materials_root') or run.parent).resolve()
    if materials_root.name=='runs': materials_root=materials_root.parent
    if not (materials_root/'inputs').is_dir() or not (materials_root/'runs').is_dir(): raise ValueError('materials_root must contain inputs/ and runs/')
    if materials_root not in run.parents: raise ValueError('collection run directory must be inside explicit materials_root')
    rm_path=run/'run_manifest.json'
    rm_before=sha256_file(rm_path) if rm_path.exists() else None; rm=load_json(rm_path) if rm_path.exists() else {}
    selected_path=Path(cfg['selected_tasks_file']); selected_hash=sha256_file(selected_path)
    if rm.get('selected_tasks_sha256') and rm['selected_tasks_sha256']!=selected_hash: raise ValueError('fixed selected task list hash differs from collection run metadata')
    input_path=Path(cfg['dataset_file']); dataset_hash=sha256_file(input_path)
    import pyarrow.parquet as pq
    all_rows=pq.read_table(input_path).to_pylist(); positions={r['instance_id']:i for i,r in enumerate(all_rows)}
    with selected_path.open(newline='',encoding='utf-8') as f: original_selected=list(csv.DictReader(f))
    original_ids=[r['instance_id'] for r in original_selected]
    if len(original_ids)!=len(set(original_ids)): raise ValueError('original selected list contains duplicate instance_id')
    readiness_path=Path(cfg['readiness_tasks_file']) if cfg.get('readiness_tasks_file') else None
    readiness_hash=sha256_file(readiness_path) if readiness_path and readiness_path.is_file() else None
    readiness_rows=[]
    if readiness_path:
        with readiness_path.open(newline='',encoding='utf-8') as f: readiness_rows=list(csv.DictReader(f))
        ready_ids=[r.get('instance_id','') for r in readiness_rows]
        if len(ready_ids)!=len(set(ready_ids)): raise ValueError('readiness list contains duplicate instance_id')
        missing_from_original=set(ready_ids)-set(original_ids)
        if missing_from_original: raise ValueError('readiness IDs are not members of original candidate list: '+', '.join(sorted(missing_from_original)[:10]))
        unknown=(set(original_ids)|set(ready_ids))-set(positions)
        if unknown: raise ValueError('unknown IDs in lists: '+', '.join(sorted(unknown)[:10]))
        amap=readiness_path.parent/'artifact_manifest.json'
        if amap.exists():
            a=load_json(amap); spec=next((x for x in a.get('artifacts',[]) if x.get('path')=='next_stage_tasks.csv'),None)
            if spec and (spec.get('sha256')!=readiness_hash or spec.get('size_bytes')!=readiness_path.stat().st_size): raise ValueError('readiness list hash does not match artifact manifest')
        approved={'ready_for_analysis','ready_with_caveats'}; chosen=[]
        for rr in readiness_rows:
            if rr.get('readiness') not in approved:
                excluded.append({'instance_id':rr.get('instance_id'),'reason':'readiness status not admitted: '+str(rr.get('readiness'))});continue
            iid=rr['instance_id']; base=next(x for x in all_rows if x['instance_id']==iid)
            source_run=Path(rr.get('collection_run_dir','')).resolve()
            if source_run!=run: raise ValueError(f'collection run mismatch for {iid}')
            if rr.get('base_commit')!=base.get('base_commit'): raise ValueError(f'readiness Base conflicts with dataset for {iid}')
            case=run/'cases'/iid; mp=case/'collection_manifest.json'; envp=case/'environment.json'
            if not mp.exists() or not envp.exists(): raise ValueError(f'missing source records for {iid}')
            cm=load_json(mp); env=load_json(envp); task=load_json(case/'task_record.json')
            if cm.get('collection_status')!='complete' or env.get('base_verification_status')!='matched': raise ValueError(f'not complete/Base matched: {iid}')
            if task.get('base_commit')!=rr.get('base_commit') or task.get('image')!=base.get('image') or env.get('image_ref')!=base.get('image') or env.get('image_id')!=rr.get('image_id'): raise ValueError(f'Base/image identity conflict for {iid}')
            ip=Path(rr.get('inspection_result_path',''))
            if not ip.is_file() or sha256_file(ip)!=rr.get('inspection_result_sha256'): raise ValueError(f'inspection result hash mismatch: {iid}')
            ins=load_json(ip)
            if ins.get('instance_id')!=iid or ins.get('base_commit')!=rr.get('base_commit') or ins.get('image_id')!=rr.get('image_id') or ins.get('state')!=rr.get('readiness'): raise ValueError(f'inspection result provenance mismatch: {iid}')
            if rr['readiness']=='ready_with_caveats' and not rr.get('caveats','').strip(): raise ValueError(f'missing caveats: {iid}')
            chosen.append({**rr,'_inspection_result':ins,'_collection_manifest_sha256':sha256_file(mp)})
        selected=[{'instance_id':r['instance_id'],'scope':'readiness_tasks_file','readiness':r['readiness'],'caveats':r.get('caveats',''),'inspection_result_path':r['inspection_result_path'],'inspection_result_sha256':r['inspection_result_sha256'],'inspection_result':r['_inspection_result'],'collection_run_dir':r['collection_run_dir'],'base_commit':r['base_commit'],'image_id':r['image_id'],'collection_manifest_sha256':r['_collection_manifest_sha256']} for r in chosen]
        scope='readiness_tasks_file'
        readiness_rows=chosen
    else:
        selected=[{**x,'scope':'selected_tasks_file','readiness':'original_candidate','caveats':''} for x in original_selected];scope='selected_tasks_file'
    selected.sort(key=lambda x:positions.get(x['instance_id'],10**12))
    if instance_ids:
        requested=set(instance_ids); known={x['instance_id'] for x in selected}
        missing=requested-known
        if missing: raise ValueError('requested instance_id not admitted by input lists: '+', '.join(sorted(missing)))
        selected=[x for x in selected if x['instance_id'] in requested]
    dataset={r['instance_id']:r for r in all_rows}; entries=[]; excluded=[]; limit=limit_ready or len(selected)
    for item in selected:
        iid=item['instance_id']; base=dataset.get(iid)
        if base is None: excluded.append({'instance_id':iid,'reason':'not present in dataset'}); continue
        case=run/'cases'/iid
        mpath=case/'collection_manifest.json'; manifest_hash=sha256_file(mpath) if mpath.exists() else None
        ok,detail=_verify_case(case,iid,base)
        if not ok: excluded.append({'instance_id':iid,'reason':detail}); continue
        # Recheck after collecting all hashes for this item to detect concurrent edits.
        if sha256_file(mpath)!=detail['manifest_sha256']:
            excluded.append({'instance_id':iid,'reason':'collection manifest changed while snapshotting'}); continue
        relevant={name:sha256_file(case/name) for name in REQUIRED_CASE}
        changed=[name for name,h in relevant.items() if sha256_file(case/name)!=h]
        if changed:
            excluded.append({'instance_id':iid,'reason':'source files changed during snapshot: '+', '.join(changed)}); continue
        selection=next(x for x in selected if x['instance_id']==iid)
        entries.append({'instance_id':iid,'dataset_order':positions[iid],'repo':base['repo'],'base_commit':base['base_commit'],'image_ref':base['image'],'image_id':detail['environment']['image_id'],'source_run_dir':str(run),'selection_scope':selection['scope'],'readiness':selection['readiness'],'caveats':selection.get('caveats',''),'inspection_result_path':selection.get('inspection_result_path'),'inspection_result_sha256':selection.get('inspection_result_sha256'),'inspection_result':selection.get('inspection_result'),'collection_manifest_sha256':detail['manifest_sha256'],'task_record_sha256':detail['task_record_sha256'],'source_hashes':relevant,'case_dir':str(case)})
        if len(entries)>=limit: break
    if rm_before is not None and sha256_file(rm_path)!=rm_before: raise RuntimeError('collection run metadata changed during snapshot; aborting snapshot write')
    sid=run_id or time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())+'-'+hashlib.sha256((dataset_hash+selected_hash+str(time.time_ns())).encode()).hexdigest()[:8]
    out=project/'runs'/sid
    if out.exists(): raise FileExistsError(f'analysis run already exists: {out}')
    out.mkdir(parents=True); (out/'cases').mkdir(); (out/'logs').mkdir()
    prompt_dir=Path(__file__).resolve().parents[2]/'prompts'; schema=Path(__file__).resolve().parents[2]/'schemas/analysis_result.schema.json'
    snapshot={'run_id':sid,'tool_version':'0.1.0','materials_root':str(materials_root),'input_run_dir':str(run),'input_run_manifest_sha256':rm_before,'dataset_file':str(input_path),'dataset_sha256':dataset_hash,'selected_tasks_file':str(selected_path),'selected_tasks_sha256':selected_hash,'readiness_tasks_file':str(readiness_path) if readiness_path else None,'readiness_tasks_sha256':readiness_hash,'readiness_scope':scope,'readiness_rows':readiness_rows,'prompt_version':'0.1.0','prompt_hashes':{p.name:sha256_file(p) for p in prompt_dir.glob('*.md')},'schema_sha256':sha256_file(schema),'config_sha256':cfg['_config_sha256'],'provider_configured':False,'created_at':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'ready_count':len(entries),'readiness_counts':dict(__import__('collections').Counter(e.get('readiness') for e in entries)),'snapshot_tasks':entries,'excluded_or_not_ready':excluded}
    write_json(out/'input_snapshot.json',snapshot)
    manifest={'run_id':sid,'tool_version':'0.1.0','status':'evidence_pending','planned_tasks':len(entries),'analysis_succeeded':0,'analysis_failed':0,'started_at':snapshot['created_at'],'input_snapshot_sha256':sha256_file(out/'input_snapshot.json'),'provider_configured':False}
    write_json(out/'run_manifest.json',manifest)
    return out,snapshot
