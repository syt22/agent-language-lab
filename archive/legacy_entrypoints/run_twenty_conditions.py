#!/usr/bin/env python3
"""One fixed round, serial (therefore <=2 concurrent), never retries a condition."""
import argparse,json,hashlib,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def main():
    p=argparse.ArgumentParser();p.add_argument('--manifest',required=True,type=Path);p.add_argument('--run-dir',required=True,type=Path);p.add_argument('--execute',action='store_true');p.add_argument('--allow-real-model',action='store_true');a=p.parse_args()
    m=json.loads(a.manifest.read_text())
    for f in m['files']:
        if hashlib.sha256(Path(f['path']).read_bytes()).hexdigest()!=f['sha256']:raise ValueError('frozen input changed: '+f['path'])
    run=a.run_dir.resolve()
    if (ROOT/'runs') not in run.parents:raise ValueError('explicit new directory inside project runs required')
    if run.exists():raise FileExistsError('round directory already exists; no resume or automatic retry')
    commands=[]
    for c in m['conditions']:
        commands.append([str(ROOT/'.venv-agent/bin/python'),str(ROOT/'scripts/run_agent.py'),'--run-dir',str(run/c['condition_id']),'--instance-id',c['instance_id'],'--implementation-language',c['implementation_language'],'--agent-config',str(ROOT/'config/agent.qwen.unlimited-500k.yaml'),'--real','--allow-real-model'])
    if not a.execute:
        print(json.dumps({'dry_run':True,'concurrency':1,'commands':commands},indent=2));return
    if not a.allow_real_model:raise ValueError('--execute also requires --allow-real-model')
    # Refuse another project Agent process or an active managed workspace.
    active=subprocess.check_output(['docker','ps','-q','--filter','label=implementation-pilot.step3.role=workspace'],text=True,timeout=30).strip()
    processes=subprocess.check_output(['ps','-eo','pid,args'],text=True,timeout=30).splitlines()
    if active or any('scripts/run_agent.py' in line and str(ROOT) in line for line in processes):raise RuntimeError('conflicting project experiment; no processes stopped')
    run.mkdir();(run/'round_manifest.json').write_text(json.dumps(m,indent=2))
    for c,cmd in zip(m['conditions'],commands):
        with (run/(c['condition_id']+'.driver.log')).open('w') as log:
            x=subprocess.run(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        result=run/c['condition_id']/c['instance_id']/'agent_result.json'
        if not result.exists():raise RuntimeError('executor failed; stop subsequent conditions (no retry)')
        d=json.loads(result.read_text());e=d.get('evaluation') or {}
        if d.get('status') in ('agent_error','infrastructure_error','interrupted') or e.get('status')=='executor_error' or d.get('error') or e.get('cleanup_error'):
            raise RuntimeError('API/adapter/executor anomaly; preserve run and stop subsequent starts (no retry)')
        # Submitted/Token/time/format limits and ordinary build/test failures are observations.
if __name__=='__main__':main()
