import hashlib,json,subprocess
from pathlib import Path,PurePosixPath
from .io import load_json,write_json,sha256_file

def _git(cid,repo,*args,timeout=45):
    return subprocess.run(['docker','exec',cid,'env','GIT_OPTIONAL_LOCKS=0','GIT_CONFIG_NOSYSTEM=1','git','-C',repo,'-c','diff.external=','-c','core.pager=cat',*args],capture_output=True,timeout=timeout)

def _start_container(image_id,run_id,iid):
    label=f'swe-multilang-feasibility.run={run_id}.task={iid}'
    c=subprocess.run(['docker','create','--label',label,'--network','none','--read-only','--tmpfs','/tmp:rw,noexec,nosuid,size=128m','--cpus','2','--memory','4g','--pids-limit','256','--entrypoint','/bin/sh',image_id,'-c','sleep 600'],capture_output=True,text=True,timeout=40)
    if c.returncode: raise RuntimeError('container create failed: '+c.stderr[-500:])
    cid=c.stdout.strip()
    try: subprocess.run(['docker','start',cid],capture_output=True,text=True,timeout=40,check=True)
    except Exception:
        subprocess.run(['docker','rm','-f',cid],capture_output=True,timeout=20); raise
    return cid,label

def _locate_repo(cid):
    q='find / -maxdepth 5 -type d -name .git -print 2>/dev/null | head -30'
    p=subprocess.run(['docker','exec',cid,'/bin/sh','-c',q],capture_output=True,text=True,timeout=45)
    for line in p.stdout.splitlines():
        path=PurePosixPath(line.strip())
        if not any(str(path).startswith(x) for x in ('/proc','/sys','/dev')): return str(path.parent)
    raise RuntimeError('repository .git directory not found')

def _read_worktree(cid,repo,path):
    p=subprocess.run(['docker','exec',cid,'cat',str(PurePosixPath(repo)/path)],capture_output=True,timeout=40)
    if p.returncode: raise FileNotFoundError(path)
    return p.stdout.decode(errors='replace')

def _ev(eid,source,path,content,start=None,end=None,provenance='base_git'):
    return {'evidence_id':eid,'source':source,'path':path,'line_start':start,'line_end':end,'provenance':provenance,'content':content,'sha256':hashlib.sha256(content.encode()).hexdigest()}

def _lang(paths,config):
    counts={}; unrecognized=[]; excluded=0; excluded_dirs=set(config.get('excluded_directories',[])); ext=config.get('language_extensions',{})
    for name in paths:
        p=PurePosixPath(name)
        if excluded_dirs.intersection(p.parts): excluded+=1;continue
        suffix='.'+p.name.rsplit('.',1)[-1] if '.' in p.name else ''
        if suffix not in ext: unrecognized.append(name);continue
        lang=ext[suffix]; counts[lang]=counts.get(lang,0)+1
    return {'tracked_file_counts_by_language':dict(sorted(counts.items())),'recognized_files':sum(counts.values()),'unrecognized_paths':unrecognized,'excluded_paths':excluded,'method':'git ls-files with configured extension map; descriptive only, not a capability judgment'}

def evidence_character_budget(analysis):
    return analysis.get('max_evidence_characters',analysis.get('max_input_characters',180000))

def build_evidence(cfg,run_dir,instance_id):
    run=Path(run_dir); snap=load_json(run/'input_snapshot.json'); entry=next((x for x in snap['snapshot_tasks'] if x['instance_id']==instance_id),None)
    if not entry: raise ValueError('instance_id is not in immutable input snapshot')
    case=Path(entry['case_dir']); names=('collection_manifest.json','task_record.json','environment.json','patch_files.json','gold.patch','test.patch','file_inventory.jsonl')
    before={n:sha256_file(case/n) for n in names}
    record=load_json(case/'task_record.json'); env=load_json(case/'environment.json'); patchmeta=load_json(case/'patch_files.json')
    if record.get('base_commit')!=entry['base_commit'] or env.get('base_verification_status')!='matched': raise ValueError('Base provenance mismatch')
    evidence=[]; omissions=[]; files=[]
    for eid,src,path,content,prov in [
        ('req.problem','problem_statement','problem_statement.md',str(record.get('problem_statement') or ''),'dataset'),
        ('req.hints','hints_text','hints_text.md',str(record.get('hints_text') or ''),'dataset'),
        ('patch.gold','gold_patch','gold.patch',(case/'gold.patch').read_text(errors='replace'),'researcher_gold_patch'),
        ('patch.test','test_patch','test.patch',(case/'test.patch').read_text(errors='replace'),'researcher_test_patch'),
        ('tests.fail_to_pass','FAIL_TO_PASS','task_record.json',json.dumps(record.get('FAIL_TO_PASS'),ensure_ascii=False),'dataset'),
        ('tests.pass_to_pass','PASS_TO_PASS','task_record.json',json.dumps(record.get('PASS_TO_PASS'),ensure_ascii=False),'dataset')]: evidence.append(_ev(eid,src,path,content,provenance=prov))
    for section in ('implementation','tests'):
        for f in patchmeta.get(section,{}).get('files',[]):
            for path in (f.get('old_path'),f.get('new_path')):
                if path and path not in files: files.append(path)
    outcase=run/'cases'/instance_id; outcase.mkdir(parents=True,exist_ok=True)
    cid,label=_start_container(entry['image_id'],run.name,instance_id); repo=None
    try:
        repo=_locate_repo(cid); head=_git(cid,repo,'rev-parse','HEAD').stdout.decode().strip()
        if head!=entry['base_commit']: raise RuntimeError('container HEAD differs from Base')
        status=_git(cid,repo,'status','--porcelain=v1','--untracked-files=all').stdout.decode(errors='replace')
        tracked=[x.decode(errors='surrogateescape') for x in _git(cid,repo,'ls-files','-z').stdout.split(b'\0') if x]
        tree=subprocess.run(['docker','exec',cid,'find','-P',repo,'-mindepth','1','-maxdepth',str(cfg['analysis'].get('tree_max_depth',5)),'-not','-path',repo+'/.git*','-printf','%P\n'],capture_output=True,timeout=60)
        alltree=tree.stdout.decode(errors='replace').splitlines(); treelim=cfg['analysis'].get('tree_max_entries',10000)
        treeobj={'paths':alltree[:treelim],'omitted':max(0,len(alltree)-treelim),'max_depth':cfg['analysis'].get('tree_max_depth',5),'max_entries':treelim}
        for path in files:
            try: content=_git(cid,repo,'show',f'HEAD:{path}').stdout.decode(errors='replace'); provenance='base_git'
            except Exception: content='';provenance='unavailable'
            if not content:
                exists=subprocess.run(['docker','exec',cid,'test','-f',str(PurePosixPath(repo)/path)],capture_output=True,timeout=15)
                if exists.returncode==0: content=_read_worktree(cid,repo,path);provenance='workspace_only_or_base_blob_unavailable'
                else:
                    omissions.append({'path':path,'reason':'path absent from Base and workspace; raw patch retained'});continue
            original_chars=len(content); line_count=content.count('\n')+1; limit=30000
            if original_chars>limit:
                half=limit//2; content=content[:half]+f'\n[OMITTED {original_chars-limit} CHARACTERS]\n'+content[-half:]
                omissions.append({'path':path,'original_characters':original_chars,'included_characters':len(content),'reason':'per-file evidence budget'})
            eid='src.'+hashlib.sha256(path.encode()).hexdigest()[:12]
            evidence.append(_ev(eid,'source_file',path,content,1,line_count,provenance))
        configs=[p for p in tracked if PurePosixPath(p).parent==PurePosixPath('.') and PurePosixPath(p).name.lower() in {'pom.xml','package.json','go.mod','cargo.toml','pyproject.toml','setup.py','makefile','cmakelists.txt','build.gradle','build.gradle.kts'}]
        for path in configs:
            if path in files:continue
            try: content=_git(cid,repo,'show',f'HEAD:{path}').stdout.decode(errors='replace')
            except Exception:continue
            evidence.append(_ev('config.'+hashlib.sha256(path.encode()).hexdigest()[:12],'build_configuration',path,content,1,content.count('\n')+1))
        lang=_lang(tracked,cfg['analysis']); tools={}
        for name in ('git','python3','node','go','rustc','java','gcc','clang'):
            p=subprocess.run(['docker','exec',cid,'/bin/sh','-c','command -v "$1" >/dev/null 2>&1 && "$1" --version 2>&1 | head -1 || true','sh',name],capture_output=True,text=True,timeout=10)
            tools[name]=p.stdout.strip() or None
        q='(ffi|cgo|jni|pyo3|wasm|plugin|subprocess|child_process|dlopen|native extension)'
        search=subprocess.run(['docker','exec',cid,'rg','-n','-i','--no-heading','--glob','!node_modules/**','--glob','!vendor/**','--glob','!build/**',q,repo],capture_output=True,text=True,timeout=40)
        matches=search.stdout.splitlines(); cross={'query':q,'matches':matches[:500],'omitted':max(0,len(matches)-500),'returncode':search.returncode}
    finally: subprocess.run(['docker','rm','-f',cid],capture_output=True,timeout=30)
    for n,h in before.items():
        if sha256_file(case/n)!=h: raise RuntimeError(f'upstream input changed during evidence preparation: {n}')
    budget=evidence_character_budget(cfg['analysis']); used=0
    for e in evidence:
        if used+len(e['content'])>budget:
            available=max(0,budget-used); original=e['content']; e['content']=original[:available]+'\n[TRUNCATED by total evidence budget]' if available else '[OMITTED by total evidence budget]'; e['sha256']=hashlib.sha256(e['content'].encode()).hexdigest(); omissions.append({'evidence_id':e['evidence_id'],'reason':'total evidence budget','original_characters':len(original),'included_characters':len(e['content'])})
        used+=len(e['content'])
    readiness_evidence={'readiness':entry.get('readiness'),'caveats':entry.get('caveats',''),'inspection_result_path':entry.get('inspection_result_path'),'inspection_result_sha256':entry.get('inspection_result_sha256'),'inspection_result':entry.get('inspection_result')}
    evidence.append(_ev('workspace.readiness','workspace_readiness',entry.get('inspection_result_path') or 'readiness_tasks_file',json.dumps(readiness_evidence,ensure_ascii=False,sort_keys=True),provenance='independent_workspace_inspection'))
    bundle={'instance_id':instance_id,'dataset_order':entry['dataset_order'],'selection_scope':entry.get('selection_scope'),'readiness':entry.get('readiness'),'caveats':entry.get('caveats',''),'inspection_result_path':entry.get('inspection_result_path'),'inspection_result_sha256':entry.get('inspection_result_sha256'),'inspection_result':entry.get('inspection_result'),'base_commit':entry['base_commit'],'image_id':entry['image_id'],'source_run_dir':entry['source_run_dir'],'repository_path_in_container':repo,'head':head,'workspace_differences':status,'directory_tree':treeobj,'language_inventory':lang,'toolchain_versions':tools,'cross_language_search':cross,'evidence':evidence,'omissions':omissions,'total_evidence_characters':used,'bundle_status':'ready'}
    write_json(outcase/'evidence_bundle.json',bundle)
    md=['# Evidence bundle: '+instance_id,'',f"Base: `{head}`",f"Image ID: `{entry['image_id']}`",f"Repo path: `{repo}`",f"Evidence items: {len(evidence)}; omissions: {len(omissions)}",'']
    for e in evidence: md.extend([f"## {e['evidence_id']} — {e['source']} ({e['path']})",'',f"SHA-256: `{e['sha256']}`; provenance: {e['provenance']}",'','```text',e['content'],'```',''])
    (outcase/'evidence_bundle.md').write_text('\n'.join(md))
    arts={n:{'size_bytes':(outcase/n).stat().st_size,'sha256':sha256_file(outcase/n)} for n in ('evidence_bundle.json','evidence_bundle.md')}
    write_json(outcase/'evidence_manifest.json',{'instance_id':instance_id,'bundle_status':'ready','input_hashes':before,'source_manifest_sha256':before['collection_manifest.json'],'base_commit':entry['base_commit'],'image_id':entry['image_id'],'head':head,'files_seen':files,'omissions':omissions,'artifacts':arts})
    return bundle

def import_verified_evidence(source_run_dir,target_run_dir,instance_id):
    """Import an existing bundle only after verifying both snapshots and all registered hashes."""
    source=Path(source_run_dir).resolve(); target=Path(target_run_dir).resolve(); iid=instance_id
    ss=load_json(source/'input_snapshot.json'); ts=load_json(target/'input_snapshot.json')
    se=next((x for x in ss.get('snapshot_tasks',[]) if x.get('instance_id')==iid),None)
    te=next((x for x in ts.get('snapshot_tasks',[]) if x.get('instance_id')==iid),None)
    if not se or not te: raise ValueError('instance_id must exist in source and target snapshots')
    for field in ('base_commit','image_id','readiness','inspection_result_sha256','collection_manifest_sha256','task_record_sha256'):
        if se.get(field)!=te.get(field): raise ValueError(f'source/target snapshot mismatch: {field}')
    src_case=source/'cases'/iid; dst_case=target/'cases'/iid
    sm_path=src_case/'evidence_manifest.json'; bundle_path=src_case/'evidence_bundle.json'; md_path=src_case/'evidence_bundle.md'
    sm=load_json(sm_path); record=load_json(src_case/'analysis_manifest.json') if (src_case/'analysis_manifest.json').exists() else {}
    if sm.get('instance_id')!=iid or sm.get('bundle_status')!='ready': raise ValueError('source evidence manifest identity/status invalid')
    if sm.get('base_commit')!=se.get('base_commit') or sm.get('image_id')!=se.get('image_id') or sm.get('head')!=se.get('base_commit'): raise ValueError('source evidence Base/image mismatch')
    if sm.get('source_manifest_sha256')!=se.get('collection_manifest_sha256'): raise ValueError('source evidence collection manifest mismatch')
    for name,spec in sm.get('artifacts',{}).items():
        path=src_case/name
        if not path.is_file() or path.stat().st_size!=spec.get('size_bytes') or sha256_file(path)!=spec.get('sha256'): raise ValueError(f'source evidence artifact hash mismatch: {name}')
    bundle=load_json(bundle_path)
    if bundle.get('instance_id')!=iid or bundle.get('base_commit')!=se.get('base_commit') or bundle.get('image_id')!=se.get('image_id') or bundle.get('readiness')!=se.get('readiness') or bundle.get('inspection_result_sha256')!=se.get('inspection_result_sha256'):
        raise ValueError('source evidence bundle provenance mismatch')
    if bundle.get('source_run_dir')!=se.get('source_run_dir'): raise ValueError('source evidence bundle points to a different collection run')
    src_material=Path(se['case_dir']);
    for name,digest in se.get('source_hashes',{}).items():
        p=src_material/name
        if not p.is_file() or sha256_file(p)!=digest: raise ValueError(f'upstream source artifact changed: {name}')
    cm=src_material/'collection_manifest.json'
    if sha256_file(cm)!=se.get('collection_manifest_sha256'): raise ValueError('upstream collection manifest changed')
    dst_case.mkdir(parents=True,exist_ok=True)
    import shutil
    for name in ('evidence_bundle.json','evidence_bundle.md'):
        shutil.copyfile(src_case/name,dst_case/name)
    artifacts={name:{'size_bytes':(dst_case/name).stat().st_size,'sha256':sha256_file(dst_case/name)} for name in ('evidence_bundle.json','evidence_bundle.md')}
    fresh={'instance_id':iid,'bundle_status':'ready','base_commit':se['base_commit'],'image_id':se['image_id'],'head':se['base_commit'],'readiness':se.get('readiness'),'inspection_result_sha256':se.get('inspection_result_sha256'),'source_manifest_sha256':se['collection_manifest_sha256'],'upstream_source_hashes':se['source_hashes'],'imported_from':{'run_dir':str(source),'source_input_snapshot_sha256':sha256_file(source/'input_snapshot.json'),'source_evidence_manifest_sha256':sha256_file(sm_path),'source_analysis_manifest_sha256':sha256_file(src_case/'analysis_manifest.json') if (src_case/'analysis_manifest.json').exists() else None,'source_artifacts':{name:{'size_bytes':spec['size_bytes'],'sha256':spec['sha256']} for name,spec in sm['artifacts'].items()}},'artifacts':artifacts,'verification':'freshly verified against source and target snapshots and upstream registered hashes'}
    write_json(dst_case/'evidence_manifest.json',fresh)
    return fresh
