import argparse,csv,json,sys,hashlib
from pathlib import Path
import yaml
from .io import load_config,load_json,write_json,sha256_file,read_key
from .snapshot import build_snapshot
from .evidence import build_evidence,import_verified_evidence
from .analysis import analyze_task,SCHEMA,validate
from .aggregate import aggregate

def main(argv=None):
    ap=argparse.ArgumentParser(prog='swe-multilang-feasibility'); ap.add_argument('--config',default='config/analysis.yaml')
    sp=ap.add_subparsers(dest='command',required=True)
    sp.add_parser('doctor')
    s=sp.add_parser('snapshot');s.add_argument('--collection-run-dir',required=True);s.add_argument('--limit-ready',type=int);s.add_argument('--run-id');s.add_argument('--instance-id',action='append')
    ie=sp.add_parser('import-evidence');ie.add_argument('--run-dir',required=True);ie.add_argument('--source-run-dir',required=True);ie.add_argument('--instance-id',required=True)
    p=sp.add_parser('plan');p.add_argument('--run-dir',required=True)
    b=sp.add_parser('build-evidence');b.add_argument('--run-dir',required=True);b.add_argument('--instance-id',action='append');b.add_argument('--limit',type=int)
    a=sp.add_parser('analyze');a.add_argument('--run-dir',required=True);a.add_argument('--instance-id',action='append');a.add_argument('--limit',type=int);a.add_argument('--online',action='store_true')
    g=sp.add_parser('aggregate');g.add_argument('--run-dir',required=True)
    v=sp.add_parser('validate-run');v.add_argument('--run-dir',required=True)
    args=ap.parse_args(argv)
    try: cfg=load_config(args.config)
    except Exception as e: print(f'configuration error: {e}',file=sys.stderr);return 2
    project=Path(cfg['project_dir'])
    if args.command=='doctor':
        import shutil,subprocess
        print(json.dumps({'python':sys.version.split()[0],'docker':shutil.which('docker'),'docker_access':subprocess.run(['docker','info'],capture_output=True).returncode==0 if shutil.which('docker') else False,'provider_configured':all(str(cfg['provider'].get(k,'')).strip() for k in ('name','base_url','api_mode','model','api_key_file'))},indent=2));return 0
    if args.command=='snapshot':
        run,snap=build_snapshot(cfg,args.collection_run_dir,args.run_id,args.limit_ready,args.instance_id);print(json.dumps({'run_dir':str(run),'snapshot_tasks':len(snap['snapshot_tasks']),'excluded':len(snap['excluded_or_not_ready'])},indent=2));return 0
    run=Path(args.run_dir).resolve(); runs=(project/'runs').resolve()
    if runs not in run.parents or not (run/'input_snapshot.json').is_file(): raise ValueError('explicit valid analysis --run-dir required')
    snap=load_json(run/'input_snapshot.json')
    if args.command=='import-evidence':
        manifest=import_verified_evidence(args.source_run_dir,run,args.instance_id);print(json.dumps({'instance_id':args.instance_id,'status':'imported_verified','artifacts':manifest['artifacts']},indent=2));return 0
    if args.command=='plan':
        print(json.dumps({'run_id':snap['run_id'],'snapshot_tasks':len(snap['snapshot_tasks']),'evidence_ready':sum((run/'cases'/x['instance_id']/'evidence_bundle.json').exists() for x in snap['snapshot_tasks']),'pending':sum(not (run/'cases'/x['instance_id']/'analysis_result.json').exists() for x in snap['snapshot_tasks']),'provider_configured':False},indent=2));return 0
    if args.command=='build-evidence':
        items=[x['instance_id'] for x in snap['snapshot_tasks']]
        if args.instance_id: items=[x for x in items if x in set(args.instance_id)]
        if args.limit: items=items[:args.limit]
        done=[]
        for iid in items:
            path=run/'cases'/iid/'evidence_bundle.json'
            if path.exists():
                man=load_json(run/'cases'/iid/'evidence_manifest.json')
                if man.get('bundle_status')=='ready' and man['artifacts']['evidence_bundle.json']['sha256']==sha256_file(path): done.append({'instance_id':iid,'status':'cached'});continue
            try: result=build_evidence(cfg,run,iid);done.append({'instance_id':iid,'status':result['bundle_status']})
            except Exception as e: done.append({'instance_id':iid,'status':'failed','error_type':type(e).__name__,'error':' '.join(str(e).split())[:500]})
        print(json.dumps(done,indent=2));return 0 if all(x['status'] in ('ready','cached') for x in done) else 1
    if args.command=='analyze':
        if not args.online: raise ValueError('analyze requires explicit --online')
        key=read_key(cfg['provider'])
        from .provider import OpenAICompatible
        provider=OpenAICompatible(cfg['provider'],key); items=[x['instance_id'] for x in snap['snapshot_tasks']]
        if args.instance_id: items=[x for x in items if x in set(args.instance_id)]
        if args.limit: items=items[:args.limit]
        out=[]
        for iid in items:
            if not (run/'cases'/iid/'evidence_bundle.json').exists(): out.append({'instance_id':iid,'status':'evidence_missing'});continue
            out.append(analyze_task(cfg,run,iid,provider))
        aggregate(run); print(json.dumps(out,indent=2));return 0
    if args.command=='aggregate': print(json.dumps(aggregate(run),indent=2));return 0
    if args.command=='validate-run':
        errors=[]; ids=[x['instance_id'] for x in snap['snapshot_tasks']]
        source_manifest=Path(cfg['collection_run_dir'])/'run_manifest.json'
        if not source_manifest.exists() or sha256_file(source_manifest)!=snap['input_run_manifest_sha256']: errors.append('source collection run manifest changed after snapshot')
        if sha256_file(Path(cfg['dataset_file']))!=snap['dataset_sha256']: errors.append('dataset file changed after snapshot')
        if sha256_file(Path(cfg['selected_tasks_file']))!=snap['selected_tasks_sha256']: errors.append('selected task list changed after snapshot')
        if len(ids)!=len(set(ids)): errors.append('duplicate snapshot instance_id')
        for iid in ids:
            c=run/'cases'/iid
            if (c/'evidence_bundle.json').exists():
                m=load_json(c/'evidence_manifest.json')
                for name,spec in m['artifacts'].items():
                    f=c/name
                    if not f.is_file() or sha256_file(f)!=spec['sha256'] or f.stat().st_size!=spec['size_bytes']: errors.append(f'{iid}: evidence artifact mismatch {name}')
            if (c/'analysis_result.json').exists():
                result=load_json(c/'analysis_result.json'); bundle=load_json(c/'evidence_bundle.json'); errors.extend(f'{iid}: {e}' for e in validate(result,iid,bundle))
        if (run/'aggregate/artifact_manifest.json').exists():
            am=load_json(run/'aggregate/artifact_manifest.json')
            for x in am['artifacts']:
                f=run/'aggregate'/x['path']
                if not f.exists() or sha256_file(f)!=x['sha256'] or f.stat().st_size!=x['size_bytes']: errors.append('aggregate artifact mismatch: '+x['path'])
        for entry in snap['snapshot_tasks']:
            source=Path(entry['case_dir'])
            mp=source/'collection_manifest.json'
            if not mp.exists() or sha256_file(mp)!=entry['collection_manifest_sha256']: errors.append(entry['instance_id']+': source collection manifest changed')
            for name,digest in entry['source_hashes'].items():
                if not (source/name).is_file() or sha256_file(source/name)!=digest: errors.append(entry['instance_id']+': source artifact changed '+name)
        print(json.dumps({'valid':not errors,'snapshot_tasks':len(ids),'errors':errors},indent=2));return 0 if not errors else 1
    return 2

if __name__=='__main__': raise SystemExit(main())
