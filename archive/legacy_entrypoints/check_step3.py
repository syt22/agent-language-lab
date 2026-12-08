#!/usr/bin/env python3
"""Researcher-only acceptance: gold never enters a development workspace."""
import argparse,json,sys,tempfile
from pathlib import Path
from workspace_runner import ROOT,load_task,run_path,evaluate,overall

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-dir',required=True);a=ap.parse_args();run=run_path(a.run_dir)
    empty=run/'empty.patch'
    if empty.exists():raise FileExistsError('acceptance run already exists')
    empty.write_bytes(b'')
    results=[]
    for t in json.loads((ROOT/'config/tasks.json').read_text())['tasks']:
        t,image=load_task(t['instance_id'])
        for state in ('empty','gold'):
            patch=empty if state=='empty' else Path(t['task_material_dir'])/'gold.patch'
            results.append({'acceptance_state':state,**evaluate(t,image,run_path(run/state),patch)})
    (run/'summary.json').write_text(json.dumps({'results':results},indent=2)+'\n')
    for r in results:
        expected='passed' if r['acceptance_state']=='gold' else ('build_failed_target_missing' if r['instance_id']=='google__gson-2024' else 'test_failed')
        assert r['status']==expected,(r['instance_id'],r['acceptance_state'],r['status'])
        assert r.get('candidate_and_test_diff_unchanged') and r.get('container_removed')
    print('Six acceptance states match expected baselines.')
if __name__=='__main__':main()
