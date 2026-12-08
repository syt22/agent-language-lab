#!/usr/bin/env python3
"""Two-slot continuation of an existing frozen round; no retries or overwrites."""
import argparse,fcntl,hashlib,json,os,subprocess,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def anomaly(d):
    e=d.get('evaluation') or {}
    reasons=[]
    if not isinstance(e,dict):reasons.append('invalid evaluation record');e={}
    if d.get('instance_id') is None:reasons.append('result missing task identity')
    if d.get('status') in ('agent_error','infrastructure_error','interrupted'):reasons.append('agent infrastructure/error status')
    if d.get('error'):reasons.append('agent error recorded')
    if not d.get('evaluation'):reasons.append('evaluation absent')
    if e.get('status')=='executor_error' or e.get('error'):reasons.append('evaluation executor error')
    if e.get('cleanup_error') or e.get('container_removed') is not True:reasons.append('evaluation cleanup incomplete')
    if d.get('workspace_container_removed') is not True:reasons.append('workspace cleanup incomplete')
    return reasons

def inventory(run,conditions):
    completed=[];pending=[];blocked=[]
    for c in conditions:
        p=run/c['condition_id'];result=p/c['instance_id']/'agent_result.json'
        if result.is_file():
            d=json.loads(result.read_text());completed.append(c)
            if d.get('instance_id')!=c['instance_id']:blocked.append({'condition_id':c['condition_id'],'reasons':['result task identity mismatch']})
            if anomaly(d):blocked.append({'condition_id':c['condition_id'],'reasons':anomaly(d)})
        elif p.exists():blocked.append({'condition_id':c['condition_id'],'reasons':['directory exists without final result; investigation required']})
        else:pending.append(c)
    return completed,pending,blocked

def command(run,c):
    return [str(ROOT/'.venv-agent/bin/python'),str(ROOT/'scripts/run_agent.py'),'--run-dir',str(run/c['condition_id']),'--instance-id',c['instance_id'],'--implementation-language',c['implementation_language'],'--agent-config',str(ROOT/'config/agent.qwen.unlimited-500k.yaml'),'--real','--allow-real-model']

def schedule(run,conditions,logs,popen=subprocess.Popen,pause=time.sleep):
    done,pending,blocked=inventory(run,conditions)
    if blocked:raise RuntimeError('existing anomalies: '+json.dumps(blocked))
    active={};events=[];halt=False
    def save():
        (logs/'scheduler_status.json').write_text(json.dumps({'active':list(active),'completed_before':len(done),'pending':len(pending),'halted':halt,'events':events},indent=2)+'\n')
    try:
        while pending or active:
            # Reap all ready children before filling slots: detect anomalies first.
            for key,(proc,handle,c) in list(active.items()):
                rc=proc.poll()
                if rc is None:continue
                handle.close();del active[key]
                result=run/key/c['instance_id']/'agent_result.json'
                reasons=anomaly(json.loads(result.read_text())) if result.is_file() else ['child ended without final result']
                events.append({'condition_id':key,'event':'finished','exit_code':rc,'anomalies':reasons,'result_sha256':hashlib.sha256(result.read_bytes()).hexdigest() if result.is_file() else None,'time':time.time()})
                if reasons:halt=True
                save();print(json.dumps(events[-1]),flush=True)
            while pending and len(active)<2 and not halt:
                c=pending.pop(0);key=c['condition_id']
                if (run/key).exists():halt=True;events.append({'condition_id':key,'event':'blocked','reason':'condition directory appeared'});break
                log=(logs/(key+'.parallel-driver.log')).open('x')
                try:proc=popen(command(run,c),cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
                except Exception:
                    log.close();halt=True;raise
                active[key]=(proc,log,c);events.append({'condition_id':key,'event':'started','pid':proc.pid,'time':time.time()});save();print(json.dumps(events[-1]),flush=True)
            if halt and not active:break
            if active:pause(1)
        save()
        return not halt
    except BaseException:
        # Never kill running Agents on scheduler error/interruption; drain them.
        for proc,handle,c in active.values():
            proc.wait();handle.close()
        raise

def check_conflicts():
    for p in Path('/proc').iterdir():
        if not p.name.isdigit() or int(p.name)==os.getpid():continue
        try:
            if p.stat().st_uid!=os.getuid():continue
            args=[x.decode() for x in (p/'cmdline').read_bytes().split(b'\0') if x]
            if len(args)>1 and 'python' in Path(args[0]).name and Path(args[1]).name in ('run_twenty_conditions.py','resume_twenty_parallel.py','run_agent.py'):
                cwd=Path(os.readlink(p/'cwd'))
                if cwd==ROOT or str(ROOT) in args[1]:raise RuntimeError('active project process '+p.name+': '+str(args))
        except (FileNotFoundError,PermissionError,ProcessLookupError):pass
    ids=subprocess.check_output(['docker','ps','-q','--filter','label=implementation-pilot.step3.role=workspace'],text=True,timeout=30).strip()
    if ids:raise RuntimeError('active project workspace containers; investigate first')

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--manifest',required=True,type=Path);ap.add_argument('--run-dir',required=True,type=Path);ap.add_argument('--handoff-dir',required=True,type=Path);ap.add_argument('--execute',action='store_true');ap.add_argument('--allow-real-model',action='store_true');a=ap.parse_args()
    run=a.run_dir.resolve();logs=a.handoff_dir.resolve()
    if (ROOT/'runs') not in run.parents or run not in logs.parents:raise ValueError('existing round and handoff subdirectory required')
    m=json.loads(a.manifest.read_text());assert m==json.loads((run/'round_manifest.json').read_text()),'round identity mismatch'
    for f in m['files']:
        if hashlib.sha256(Path(f['path']).read_bytes()).hexdigest()!=f['sha256']:raise ValueError('frozen input changed: '+f['path'])
    done,pending,blocked=inventory(run,m['conditions']);print(json.dumps({'completed':len(done),'remaining':len(pending),'blocked':blocked}),flush=True)
    if blocked:raise RuntimeError('existing incomplete/anomalous conditions block continuation')
    if not a.execute:return
    if not a.allow_real_model:raise ValueError('real continuation requires --allow-real-model')
    check_conflicts();logs.mkdir(exist_ok=True)
    with (run/'parallel_scheduler.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        entry={'entrypoint':str(Path(__file__).resolve()),'sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'argv':__import__('sys').argv,'concurrency':2,'frozen_manifest_modified':False,'time':time.time()}
        with (logs/'scheduler_identity.json').open('x') as f:json.dump(entry,f,indent=2)
        if not schedule(run,m['conditions'],logs):raise SystemExit(2)
if __name__=='__main__':main()
