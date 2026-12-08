import argparse, json, sys
import csv
from collections import Counter
from pathlib import Path
from .config import load_config,read_api_key
from .dataset import inspect,read_dataset,EXPECTED_SHA256
from .runner import plan,run,aggregate_existing

def main(argv=None):
    ap=argparse.ArgumentParser(prog='swe-feature-screening'); ap.add_argument('--config',default=str(Path(__file__).resolve().parents[2]/'config/screening.yaml'))
    sub=ap.add_subparsers(dest='command',required=True)
    sub.add_parser('doctor'); sub.add_parser('inspect-input'); sub.add_parser('plan')
    r=sub.add_parser('run'); r.add_argument('--instance-id'); r.add_argument('--limit',type=int); r.add_argument('--start-index',type=int); r.add_argument('--force',action='store_true'); r.add_argument('--run-id')
    a=sub.add_parser('aggregate'); a.add_argument('--run-dir',required=True)
    v=sub.add_parser('validate-run'); v.add_argument('--run-dir',required=True)
    args=ap.parse_args(argv)
    try: cfg=load_config(args.config)
    except Exception as e: print(f'Configuration error: {e}',file=sys.stderr); return 2
    if args.command=='doctor':
        issues=[]
        if not Path(cfg.get('input_file','')).is_file(): issues.append('input_file missing')
        Path(cfg.get('runs_dir','')).mkdir(parents=True,exist_ok=True)
        if cfg.get('provider',{}).get('api_key_file'):
            try: read_api_key(cfg['provider'])
            except Exception as e: issues.append(str(e))
        print(json.dumps({'ok':not issues,'issues':issues,'api_mode':cfg.get('provider',{}).get('api_mode'),'model':cfg.get('provider',{}).get('model')},indent=2)); return 0 if not issues else 1
    if args.command=='inspect-input':
        raw=str(Path(cfg['input_file']).parent.parent/'raw/data/test-00000-of-00001.parquet')
        x=inspect(cfg['input_file'],EXPECTED_SHA256,raw); print(json.dumps(x,indent=2)); return 0 if x['valid'] else 1
    if args.command=='plan': print(json.dumps(plan(cfg),indent=2)); return 0
    if args.command=='run':
        path=run(cfg,args.instance_id,args.limit,args.start_index if args.start_index is not None else cfg.get('execution',{}).get('start_index',0),args.force,args.run_id); print(path); return 0
    if args.command=='aggregate': print(json.dumps(aggregate_existing(args.run_dir),indent=2)); return 0
    if args.command=='validate-run':
        root=Path(args.run_dir); errors=[]; tasks=list((root/'tasks').glob('*/manifest.json')); statuses={}; ids=[]
        for p in tasks:
            m=json.loads(p.read_text()); ids.append(m.get('instance_id')); statuses[m.get('status')]=statuses.get(m.get('status'),0)+1
            if m.get('status')=='succeeded' and not (p.parent/'parsed_result.json').exists(): errors.append(f'{p.parent.name}: missing parsed_result')
        duplicate_ids=sorted(i for i,c in Counter(ids).items() if c>1)
        if duplicate_ids: errors.append(f'duplicate task instance_id values: {duplicate_ids}')
        agg=root/'aggregate/final_results.json'
        if agg.exists():
            data=json.loads(agg.read_text()); s=data['summary']
            if s.get('total_tasks') != s.get('succeeded',0)+s.get('failed',0): errors.append('summary.total_tasks != summary.succeeded + summary.failed')
            if sum(s['category_counts'].values())!=s['succeeded']: errors.append('category counts do not sum to succeeded')
            if len(data['tasks'])!=s['total_tasks']: errors.append('final_results.tasks count != summary.total_tasks')
            result_ids=[x.get('instance_id') for x in data.get('tasks',[])]
            if len(result_ids)!=len(set(result_ids)): errors.append('final_results.tasks contains duplicate instance_id values')
            jsonl=root/'aggregate/task_results.jsonl'
            jl=[json.loads(line) for line in jsonl.read_text().splitlines() if line.strip()] if jsonl.exists() else []
            if not jsonl.exists() or len(jl)!=s['total_tasks'] or len({x.get('instance_id') for x in jl})!=s['total_tasks']: errors.append('task_results.jsonl unique task count != summary.total_tasks')
            csv_path=root/'aggregate/task_results.csv'
            with csv_path.open(newline='',encoding='utf-8') as f: csv_rows=list(csv.DictReader(f))
            if len(csv_rows)!=s['total_tasks']: errors.append('task_results.csv data row count != summary.total_tasks')
            queue_path=root/'aggregate/review_queue.csv'
            queue=list(csv.DictReader(queue_path.open(newline='',encoding='utf-8'))) if queue_path.exists() else []
            qids=[x.get('instance_id') for x in queue]
            if len(qids)!=len(set(qids)): errors.append('review_queue.csv contains duplicate instance_id values')
            if len(set(qids))!=s.get('review_required'): errors.append('review_queue.csv unique task count != summary.review_required')
            candidates_path=root/'aggregate/feature_candidates.csv'
            candidate_rows=list(csv.DictReader(candidates_path.open(newline='',encoding='utf-8'))) if candidates_path.exists() else []
            cids=[x.get('instance_id') for x in candidate_rows]
            if len(cids)!=len(set(cids)): errors.append('feature_candidates.csv contains duplicate instance_id values')
            if len(cids)!=s.get('feature_candidates'): errors.append('feature_candidates.csv data row count != summary.feature_candidates')
            candidate_jsonl=root/'aggregate/feature_candidates.jsonl'
            cj=[json.loads(line) for line in candidate_jsonl.read_text().splitlines() if line.strip()] if candidate_jsonl.exists() else []
            if len(cj)!=s.get('feature_candidates') or len({x.get('instance_id') for x in cj})!=s.get('feature_candidates'): errors.append('feature_candidates.jsonl unique task count != summary.feature_candidates')
            if {x.get('instance_id') for x in cj}!=set(cids): errors.append('feature_candidates.csv and feature_candidates.jsonl IDs differ')
            if len(csv_rows)!=s.get('total_tasks') or len({x.get('instance_id') for x in csv_rows})!=s.get('total_tasks'): errors.append('task_results.csv unique task count != summary.total_tasks')
            if len(jl)!=s.get('total_tasks') or {x.get('instance_id') for x in jl}!={x.get('instance_id') for x in data.get('tasks',[])}: errors.append('task_results.jsonl IDs differ from final_results.tasks')
            if {x.get('instance_id') for x in data.get('tasks',[])}!={i for i in ids if i is not None}: errors.append('final_results.tasks IDs differ from single-task manifests')
            cat_total=sum(s['category_counts'].values())
            if cat_total!=s['succeeded']: errors.append('valid task_category count != summary.succeeded')
            expected_candidates={x.get('instance_id') for x in data.get('tasks',[]) if x.get('is_feature_candidate') is True}
            if set(cids)!=expected_candidates: errors.append('feature_candidates.csv IDs do not match structured candidate results')
            # The artifact manifest must list the generated candidate exports and their actual hashes.
            am=root/'aggregate/artifact_manifest.json'
            artifacts={x['path']:x for x in json.loads(am.read_text()).get('artifacts',[])} if am.exists() else {}
            for name in ('feature_candidates.csv','feature_candidates.jsonl'):
                p=root/'aggregate'/name
                if name not in artifacts: errors.append(f'artifact_manifest.json missing {name}')
                elif artifacts[name].get('sha256')!=__import__('hashlib').sha256(p.read_bytes()).hexdigest() or artifacts[name].get('size_bytes')!=p.stat().st_size: errors.append(f'artifact_manifest.json hash/size mismatch for {name}')
            for name in ('task_results.jsonl','task_results.csv','review_queue.csv','final_results.json'):
                p=root/'aggregate'/name
                if p.exists() and name in artifacts and (artifacts[name].get('sha256')!=__import__('hashlib').sha256(p.read_bytes()).hexdigest() or artifacts[name].get('size_bytes')!=p.stat().st_size): errors.append(f'artifact_manifest.json hash/size mismatch for {name}')
        else: errors.append('aggregate/final_results.json missing')
        print(json.dumps({'valid':not errors,'task_files':len(tasks),'statuses':statuses,'errors':errors},indent=2)); return 0 if not errors else 1
    return 2

if __name__=='__main__': raise SystemExit(main())
