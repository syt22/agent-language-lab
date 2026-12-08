"""Explicit two-slot execution of an immutable, reviewed queue; dry-run by default."""
import argparse, hashlib, json, subprocess, sys, time
from pathlib import Path
from lab_paths import ROOT, runs_root
p=argparse.ArgumentParser();p.add_argument('--manifest',type=Path,required=True);p.add_argument('--run-dir',type=Path,required=True);p.add_argument('--execute',action='store_true');p.add_argument('--allow-real-model',action='store_true');a=p.parse_args()
m=json.loads(a.manifest.read_text());conditions=m['conditions']
if len({c['condition'] for c in conditions})!=len(conditions):raise ValueError('duplicate conditions')
commands=[]
for c in conditions:
    config=(ROOT/c['config']).resolve();policy=(ROOT/m['runtime_policy']).resolve()
    commands.append([sys.executable,str(ROOT/'scripts/run_agent.py'),'--run-dir',str(a.run_dir/c['condition']),'--instance-id',c['instance_id'],'--implementation-language',c['language'],'--agent-config',str(config),'--runtime-policy',str(policy),'--action-mode','text','--real','--allow-real-model'])
if not a.execute:
    print(json.dumps(commands,indent=2));raise SystemExit(0)
if not a.allow_real_model:raise ValueError('explicit --allow-real-model required')
if runs_root() not in a.run_dir.resolve().parents:raise ValueError('batch run-dir outside LAB_RUN_ROOT')
a.run_dir.mkdir(parents=True,exist_ok=False)
files=list((ROOT/'scripts').glob('*.py'))+[ROOT/m['runtime_policy']]+[ROOT/c['config'] for c in conditions]
frozen={str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
(a.run_dir/'frozen.json').write_text(json.dumps(frozen,indent=2))
(a.run_dir/'queue.json').write_text(json.dumps(m,indent=2))
pending=list(zip(conditions,commands));active=[];halt=False
with (a.run_dir/'events.jsonl').open('x') as events:
    def event(value):events.write(json.dumps(value)+'\n');events.flush()
    while active or (pending and not halt):
        for proc,log,c in list(active):
            rc=proc.poll()
            if rc is None:continue
            log.close();active.remove((proc,log,c));result=a.run_dir/c['condition']/c['instance_id']/'agent_result.json'
            d=json.loads(result.read_text()) if result.exists() else {}
            error=str(d.get('error') or '')
            if not result.exists() or any(word in error.lower() for word in ['authentication','quota','connectionerror','persistence failed','docker daemon','no space left']):halt=True
            event({'event':'finished','condition':c['condition'],'exit':rc,'status':d.get('status'),'halt':halt})
        while pending and len(active)<2 and not halt:
            if any(hashlib.sha256(Path(f).read_bytes()).hexdigest()!=h for f,h in frozen.items()):halt=True;event({'event':'halt','reason':'frozen input changed'});break
            c,cmd=pending.pop(0);log=(a.run_dir/(c['condition']+'.log')).open('x');proc=subprocess.Popen(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT);active.append((proc,log,c));event({'event':'started','condition':c['condition'],'pid':proc.pid,'time':time.time()})
        if active:time.sleep(1)
    event({'event':'complete','halt':halt,'unstarted':[c['condition'] for c,_ in pending]})
