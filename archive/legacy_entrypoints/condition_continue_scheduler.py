#!/usr/bin/env python3
"""Two-slot frozen-round runner: preserve condition failures, stop system failures."""
import argparse,fcntl,hashlib,json,os,re,shutil,subprocess,time
from pathlib import Path
from resume_twenty_parallel import ROOT,command

AUTH=re.compile(r'authenticationerror|permissiondeniederror|unauthorized|invalid.api.key|incorrect.api.key|insufficient.quota|quota.exceeded|billing.hard.limit|model.not.found|invalid.model|invalid.api.base|unsupported.provider',re.I)
RESOURCE=re.compile(r'no space left on device|disk quota exceeded|cannot connect to the docker daemon|docker daemon.*(?:unavailable|not running)|out of memory|cannot allocate memory|resource temporarily unavailable',re.I)
NETWORK=re.compile(r'connectionerror|api.?connection|connect(?:ion)? (?:error|refused|timeout)|read.?timeout|timeout.*(?:api|request|network)|serviceunavailable|service unavailable|badgateway|gateway timeout|internalservererror|http.?5\d\d',re.I)

def classify(d):
    e=d.get('evaluation'); e=e if isinstance(e,dict) else None
    err=str(d.get('error') or '');ev_err=str(e.get('error') or '') if e else ''
    records=d.get('usage_records') or []; errors=' '.join(str(x.get('error_type',''))+' '+str(x.get('error','')) for x in records if isinstance(x,dict))
    allerrors=' '.join((err,ev_err,errors));valid=d.get('valid_model_messages');valid=valid if isinstance(valid,int) else None
    if valid is None: valid=sum(1 for x in records if isinstance(x,dict) and x.get('response_content'))
    severe='authentication_or_configuration' if AUTH.search(allerrors) else 'host_or_docker_resource' if RESOURCE.search(allerrors) else None
    api_failure=bool(records and valid==0 and any(isinstance(x,dict) and x.get('error_type') for x in records) and NETWORK.search(errors))
    network_kind='network_or_service' if api_failure else None
    cleanup={'workspace':'removed' if d.get('workspace_container_removed') is True else 'unknown_or_not_removed',
             'evaluation':'not_started' if e is None and not d.get('candidate_patch_path') else 'unknown' if e is None else 'removed' if e.get('container_removed') is True else 'not_removed_or_unknown',
             'evaluation_cleanup_error':e.get('cleanup_error') if e else None}
    category='export_failed' if 'export_error:' in err else 'condition_error' if err or (e and (e.get('error') or e.get('status')=='executor_error')) else 'observation'
    return {'category':category,'agent_status':d.get('status'),'evaluation_status':e.get('status') if e else 'not_started' if not d.get('candidate_patch_path') else 'unknown',
            'raw_error':err or None,'evaluation_error':ev_err or None,'cleanup':cleanup,'valid_model_messages':valid,'api_failure_kind':network_kind,'systemic_stop':severe}

def inventory(run,conditions):
    ids=[c['condition_id'] for c in conditions];pairs=[(c['instance_id'],c['implementation_language']) for c in conditions]
    if len(set(ids))!=len(ids) or len(set(pairs))!=len(pairs):raise ValueError('duplicate condition identity')
    done=[];pending=[];blocked=[]
    for c in conditions:
        p=run/c['condition_id'];f=p/c['instance_id']/'agent_result.json'
        if f.is_file():
            try:
                d=json.loads(f.read_text());assert d['instance_id']==c['instance_id'];done.append((c,d,classify(d)))
            except Exception as e:blocked.append({'condition_id':c['condition_id'],'reason':'unreadable or mismatched result','detail':str(e)})
        elif p.exists():blocked.append({'condition_id':c['condition_id'],'reason':'directory exists without result; unknown, investigate activity and cause'})
        else:pending.append(c)
    return done,pending,blocked

def systemic_history(done):
    # Original order is used only to detect adjacent completed service failures;
    # a successful/other result breaks the streak. Concurrent finishes use finish order.
    prev=None
    for c,d,x in done:
        if x['systemic_stop']:return x['systemic_stop']+': '+c['condition_id']
        kind=x['api_failure_kind']
        if kind and prev==kind:return 'two consecutive conditions without valid responses: '+kind
        prev=kind
    return None

def schedule(run,conditions,logs,popen=subprocess.Popen,pause=time.sleep,health=None):
    done,pending,blocked=inventory(run,conditions);active={};events=[];halt=systemic_history(done);streak=None
    if blocked:halt='missing or invalid result: '+json.dumps(blocked)
    # Preserve the final consecutive API failure of existing results.
    if done:streak=done[-1][2]['api_failure_kind']
    def emit(event):
        events.append(event)
        with (logs/'events.jsonl').open('a') as f:f.write(json.dumps(event,ensure_ascii=False)+'\n');f.flush();os.fsync(f.fileno())
        (logs/'status.json').write_text(json.dumps({'completed_before':len(done),'active':list(active),'pending':len(pending),'halt_reason':halt,'events':events},indent=2)+'\n')
        print(json.dumps(event,ensure_ascii=False),flush=True)
    for c,d,x in done:emit({'event':'existing_result','condition_id':c['condition_id'],'classification':x,'result_sha256':hashlib.sha256((run/c['condition_id']/c['instance_id']/'agent_result.json').read_bytes()).hexdigest()})
    for item in blocked:emit({'event':'missing_result','classification':'unknown_not_retried',**item})
    if halt:emit({'event':'systemic_stop','reason':halt})
    try:
        while active or (pending and not halt):
            for key,(proc,handle,c) in list(active.items()):
                rc=proc.poll()
                if rc is None:continue
                handle.close();del active[key];f=run/key/c['instance_id']/'agent_result.json'
                if not f.exists():
                    halt='child ended without result; cause unknown';emit({'event':'missing_result','condition_id':key,'exit_code':rc,'classification':'unknown_not_retried'});continue
                try:
                    d=json.loads(f.read_text());assert d['instance_id']==c['instance_id'];x=classify(d)
                except Exception as ex:halt='invalid or mismatched child result';emit({'event':'invalid_result','condition_id':key,'reason':str(ex)});continue
                if x['systemic_stop']:halt=x['systemic_stop']
                kind=x['api_failure_kind']
                if kind and streak==kind:halt='two consecutive conditions without valid responses: '+kind
                streak=kind
                emit({'event':'finished','condition_id':key,'exit_code':rc,'classification':x,'result_sha256':hashlib.sha256(f.read_bytes()).hexdigest()})
                if halt:emit({'event':'systemic_stop','reason':halt})
            while pending and len(active)<2 and not halt:
                if health:
                    try:health()
                    except Exception as ex:halt='host health: '+str(ex);emit({'event':'systemic_stop','reason':halt});break
                c=pending.pop(0);key=c['condition_id']
                if (run/key).exists():halt='condition directory appeared: '+key;emit({'event':'systemic_stop','reason':halt});break
                handle=(logs/(key+'.driver.log')).open('x')
                try:proc=popen(command(run,c),cwd=ROOT,stdout=handle,stderr=subprocess.STDOUT)
                except Exception as ex:handle.close();halt='failed to start child: '+str(ex);emit({'event':'systemic_stop','reason':halt});break
                active[key]=(proc,handle,c);emit({'event':'started','condition_id':key,'pid':proc.pid,'time':time.time()})
            if active:pause(1)
        return not halt
    except BaseException:
        for proc,handle,c in active.values():proc.wait();handle.close()
        raise

def health():
    p=subprocess.run(['docker','info','--format','{{.ID}}'],capture_output=True,timeout=20)
    if p.returncode:raise RuntimeError('Docker daemon unavailable')
    if shutil.disk_usage(ROOT).free<1024**3:raise RuntimeError('project disk has less than 1 GiB free')

def conflicts():
    for p in Path('/proc').iterdir():
        if not p.name.isdigit() or int(p.name)==os.getpid():continue
        try:
            if p.stat().st_uid!=os.getuid():continue
            argv=[x.decode(errors='replace') for x in (p/'cmdline').read_bytes().split(b'\0') if x]
            if len(argv)>1 and 'python' in Path(argv[0]).name and Path(argv[1]).name in ('run_agent.py','run_twenty_conditions.py','resume_twenty_parallel.py','condition_continue_scheduler.py'):
                if Path(os.readlink(p/'cwd'))==ROOT or str(ROOT) in argv[1]:raise RuntimeError('conflicting project process PID '+p.name)
        except (FileNotFoundError,PermissionError,ProcessLookupError):pass
    ids=subprocess.check_output(['docker','ps','-q','--filter','label=implementation-pilot.step3.role=workspace'],text=True,timeout=30).strip()
    if ids:raise RuntimeError('active project workspace containers; ownership must be resolved')

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--manifest',required=True,type=Path);ap.add_argument('--run-dir',required=True,type=Path);ap.add_argument('--events-dir',required=True,type=Path);ap.add_argument('--execute',action='store_true');ap.add_argument('--allow-real-model',action='store_true');ap.add_argument('--new-round',action='store_true');a=ap.parse_args()
    run=a.run_dir.resolve();events=a.events_dir.resolve();m=json.loads(a.manifest.read_text())
    if (ROOT/'runs') not in run.parents or run not in events.parents:raise ValueError('run and events directory identity invalid')
    for f in m['files']:
        if hashlib.sha256(Path(f['path']).read_bytes()).hexdigest()!=f['sha256']:raise ValueError('frozen input changed: '+f['path'])
    if a.new_round:
        if run.exists():raise FileExistsError('new round already exists')
    elif m!=json.loads((run/'round_manifest.json').read_text()):raise ValueError('round manifest differs from frozen manifest')
    if not a.execute:print('validated; dry-run');return
    if not a.allow_real_model:raise ValueError('explicit --allow-real-model required')
    conflicts();health()
    if a.new_round:run.mkdir();(run/'round_manifest.json').write_text(json.dumps(m,indent=2)+'\n')
    events.mkdir(exist_ok=False)
    with (run/'parallel_scheduler.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with (events/'identity.json').open('x') as f:json.dump({'entrypoint':str(Path(__file__).resolve()),'sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'argv':__import__('sys').argv,'max_concurrency':2,'frozen_manifest_modified':False},f,indent=2)
        if not schedule(run,m['conditions'],events,health=health):raise SystemExit(2)
if __name__=='__main__':main()
