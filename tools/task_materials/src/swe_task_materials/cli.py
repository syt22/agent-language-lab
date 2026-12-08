import argparse,json,sys
from pathlib import Path
import yaml
from .core import *

def main(argv=None):
    ap=argparse.ArgumentParser(prog='swe-task-materials'); ap.add_argument('--config',default='config/collection.yaml')
    sub=ap.add_subparsers(dest='command',required=True)
    sub.add_parser('doctor'); s=sub.add_parser('select-tasks'); s.add_argument('--force',action='store_true'); sub.add_parser('plan'); sub.add_parser('extract')
    c=sub.add_parser('collect'); c.add_argument('--instance-id',required=True); c.add_argument('--online',action='store_true'); c.add_argument('--run-dir')
    b=sub.add_parser('collect-batch'); b.add_argument('--run-dir',required=True); b.add_argument('--online',action='store_true'); b.add_argument('--skip-instance-id',action='append',default=[])
    a=sub.add_parser('aggregate'); a.add_argument('--run-dir',required=True)
    v=sub.add_parser('validate-run'); v.add_argument('--run-dir',required=True)
    args=ap.parse_args(argv)
    try: cfg=yaml.safe_load(Path(args.config).read_text())
    except Exception as e: print(f'config error: {e}',file=sys.stderr); return 2
    project=Path(cfg['project_dir']); paths={k:Path(cfg[k]) for k in ('dataset_file','raw_file','candidate_csv','review_csv')}
    if args.command=='doctor':
        import shutil,subprocess
        checks={'python':sys.version.split()[0],'git':shutil.which('git'),'docker_client':shutil.which('docker'),'disk_free_bytes':__import__('shutil').disk_usage(project).free}
        if checks['docker_client']:
            p=subprocess.run(['docker','info','--format','{{.OSType}} {{.Architecture}}'],capture_output=True,text=True); checks['docker_daemon_access']=p.returncode==0; checks['docker_info']=p.stdout.strip() if p.returncode==0 else p.stderr.strip()[:500]
        print(json.dumps(checks,indent=2)); return 0
    if args.command=='select-tasks': print(json.dumps(select_tasks(paths['dataset_file'],paths['candidate_csv'],paths['review_csv'],project,cfg.get('selection_count',40),args.force),indent=2)); return 0
    selection=project/'inputs/selection_manifest.json'; selected=project/'inputs/selected_tasks.csv'
    if args.command=='plan':
        if not selected.exists(): print('selected task list missing; run select-tasks first',file=sys.stderr); return 1
        rows=load_csv(selected); data=read_rows(paths['dataset_file']); by={r['instance_id']:r for r in data}
        print(json.dumps({'tasks':len(rows),'unique_repositories':len({x['repo'] for x in rows}),'unique_images':len({by[x['instance_id']]['image'] for x in rows}),'network_requests':0,'mode':cfg['collection']['mode'],'network_enabled':cfg['collection'].get('network_enabled',False)},indent=2)); return 0
    if args.command=='extract':
        if not selected.exists(): raise ValueError('run select-tasks first')
        run,manifest=create_run(project,selection,args.config); results=extract_selected(paths['dataset_file'],selected,run)
        manifest['status']='materials_extracted'; manifest['planned_tasks']=len(results); (run/'run_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n'); aggregate_run(run); print(run); return 0
    if args.command=='collect':
        if not args.online: raise PermissionError('collect requires explicit --online')
        if not cfg['collection'].get('network_enabled'): raise PermissionError('network_enabled must be true in config')
        run=resolve_run_dir(project,args.run_dir)
        if args.instance_id not in {r['instance_id'] for r in load_csv(selected)}: raise ValueError('instance_id is outside the fixed task list')
        try:
            result=collect_one(paths['dataset_file'],selected,run,args.instance_id,cfg['collection']['mode'],True,cfg['collection'].get('timeout_seconds',900),project/'cache/repositories')
        except Exception as exc:
            case=run/'cases'/args.instance_id; case.mkdir(parents=True,exist_ok=True)
            try: (case/'environment.json').write_text(json.dumps({'source_status':'unavailable','base_verification_status':'not_checked','environment_status':'collection_failed','failure_stage':'online_collection','error_type':type(exc).__name__,'error':' '.join(str(exc).split())[:1000]},indent=2)+'\n')
            except Exception: pass
            aggregate_run(run); print(json.dumps({'instance_id':args.instance_id,'collection_status':'partial','error_type':type(exc).__name__,'error':str(exc)},indent=2),file=sys.stderr); return 1
        aggregate_run(run); print(json.dumps(result,indent=2)); return 0 if result.get('collection_status')=='complete' else 1
    if args.command=='collect-batch':
        if not args.online: raise PermissionError('collect-batch requires explicit --online')
        if not cfg['collection'].get('network_enabled'): raise PermissionError('network_enabled must be true in config')
        run=resolve_run_dir(project,args.run_dir)
        from .core import run_batch
        def executor(iid,log):
            import contextlib
            with log.open('w',encoding='utf-8') as stream, contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
                return collect_one(paths['dataset_file'],selected,run,iid,cfg['collection']['mode'],True,cfg['collection'].get('timeout_seconds',900),project/'cache/repositories')
        summary=run_batch(project,run,selected,paths['dataset_file'],executor,args.skip_instance_id,project/'logs')
        print(json.dumps(summary,indent=2)); return 130 if summary.get('interrupted') else (0 if all(x['status'] in ('complete','skipped_completed','skipped_by_request') for x in summary['results']) else 1)
    if args.command=='aggregate': print(json.dumps(aggregate_run(args.run_dir),indent=2)); return 0
    if args.command=='validate-run':
        root=Path(args.run_dir); errors=[]; cases=list((root/'cases').glob('*/collection_manifest.json')); ids=[json.loads(p.read_text())['instance_id'] for p in cases]
        if len(ids)!=len(set(ids)): errors.append('duplicate case IDs')
        for p in cases:
            m=json.loads(p.read_text())
            for name,entry in m.get('artifacts',{}).items():
                f=p.parent/name
                if not f.exists() or sha256_file(f)!=entry['sha256']: errors.append(f'{p.parent.name}/{name}: checksum mismatch')
            if m.get('status') in ('materials_extracted','online_collection_complete'):
                for required in ('task_record.json','problem_statement.md','hints_text.md','gold.patch','test.patch','eval_script.sh','patch_files.json'):
                    if not (p.parent/required).exists(): errors.append(f'{p.parent.name}: missing {required}')
            if m.get('collection_status')=='complete':
                envp=p.parent/'environment.json'
                env=json.loads(envp.read_text()) if envp.exists() else {}
                needed=('task_record.json','problem_statement.md','hints_text.md','gold.patch','test.patch','eval_script.sh','patch_files.json','environment.json','file_inventory.jsonl','directory_tree.txt')
                absent=[n for n in needed if not (p.parent/n).is_file()]
                if absent: errors.append(f'{p.parent.name}: complete status missing required artifacts {absent}')
                if env.get('base_verification_status')!='matched' or env.get('inventory_status')!='complete': errors.append(f'{p.parent.name}: complete status conflicts with Base/inventory state')
        print(json.dumps({'valid':not errors,'cases':len(cases),'errors':errors},indent=2)); return 0 if not errors else 1
    return 2

if __name__=='__main__': raise SystemExit(main())
