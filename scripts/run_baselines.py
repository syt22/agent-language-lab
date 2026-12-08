#!/usr/bin/env python3
"""Six serial, isolated official baseline states; no network or host mounts."""
import argparse, datetime, hashlib, json, re, subprocess, time, xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def command(args,timeout=60):return subprocess.run(args,capture_output=True,text=True,timeout=timeout)
def evaluation_script(task):
    official=(Path(task['task_material_dir'])/'eval_script.sh').read_text()
    cmd=official.split(": '>>>>> Start Test Output'\n",1)[1].split(": '>>>>> End Test Output'",1)[0].strip()
    if task['instance_id']=='jqlang__jq-2919':
        cmd=official.split('EOF_114329324912\n',1)[1].split(": '>>>>> End Test Output'",1)[0].replace(": '>>>>> Start Test Output'",'').strip()
    script='#!/bin/bash\nset -uxo pipefail\ncd '+task['container_repository_path']+'\nexport GIT_OPTIONAL_LOCKS=0\ngit config --global --add safe.directory '+task['container_repository_path']+'\n'+cmd+'\n'
    return cmd,script

def parse_tests(log,reports,record):
    found={}
    for name,status in re.findall(r'^test (\S+) \.\.\. (ok|FAILED|ignored)\s*$',log,re.M):found[name]={'ok':'passed','FAILED':'failed','ignored':'skipped'}[status]
    for status,name in re.findall(r'^--- (PASS|FAIL|SKIP): (\S+)',log,re.M):found[name]={'PASS':'passed','FAIL':'failed','SKIP':'skipped'}[status]
    for p in reports.rglob('TEST-*.xml'):
        root=ET.parse(p).getroot()
        if root.tag=='testsuite' and not list(root.iter('testcase')):continue
        for t in root.iter('testcase'):
            found[t.get('classname','')+'#'+t.get('name','')]='failed' if t.find('failure') is not None or t.find('error') is not None else 'skipped' if t.find('skipped') is not None else 'passed'
    if record.get('log_parser')=='parse_log_jq':
        for status,name in re.findall(r'^(PASS|FAIL|SKIP|ERROR): (.+?)\s*$',log,re.M):
            found[name]={'PASS':'passed','FAIL':'failed','SKIP':'skipped','ERROR':'failed'}[status]
    if record.get('log_parser')=='parse_log_karma':
        from preact_results import resolve_karma
        found.update(resolve_karma(log,record)[0])
    if record.get('log_parser')=='parse_log_tap':
        for status,name in re.findall(r'^\s*(not ok|ok)\s+\d+\s+(.+?)\s*$',log,re.M):
            found[name]='skipped' if '# SKIP' in name else 'failed' if status=='not ok' else 'passed'
    if record.get('log_parser')=='parse_log_jest':
        clean=re.sub(r'\x1b\[[0-9;]*m','',log)
        for sign,name in re.findall(r'^\s*([✓✔✕×○])\s+(.+?)(?: \(\d+ ms\))?\s*$',clean,re.M):
            found[name]={'✓':'passed','✔':'passed','✕':'failed','×':'failed','○':'skipped'}[sign]
    if record.get('log_parser')=='parse_log_ruby_unit':
        for name,status in re.findall(r'^\s*(test_\S+?):\s*\.:.*?\((\w+)\)',log,re.M):
            found[name]={'pass':'passed','failure':'failed','error':'failed','omission':'skipped'}.get(status.lower(),'unknown')
        for name in record['FAIL_TO_PASS']+record['PASS_TO_PASS']:
            match=re.search(r'^\s*'+re.escape(name)+r':\s*([.:EFON])',log,re.M)
            if match:found[name]={'.':'passed',':':'passed','E':'failed','F':'failed','O':'skipped','N':'skipped'}[match.group(1)]
    if record.get('log_parser')=='parse_log_rspec_transformed_json':
        for name,status in re.findall(r'^(.+?) - (passed|failed|pending)\s*$',log,re.M):
            found[name]={'passed':'passed','failed':'failed','pending':'skipped'}[status]
    # Gson invokes one named method per Maven process; Surefire reuses and overwrites
    # the same XML report, so recover each invocation's status from its own log block.
    if record.get('log_parser')=='parse_log_maven':
        methods=[]
        for name in re.findall(r'-Dtest=([A-Za-z0-9_.$]+#[A-Za-z0-9_]+)',log):methods.append(name)
        starts=[m.start() for m in re.finditer(r'\+ mvnd test',log)]
        for idx,name in enumerate(methods):
            start=starts[idx] if idx<len(starts) else 0; end=starts[idx+1] if idx+1<len(starts) else len(log); block=log[start:end]
            if re.search(r'Tests run: 1, Failures: 0, Errors: 0, Skipped: 0',block): found[name]='passed'
            elif re.search(r'Tests run: 1, Failures: [1-9]|Tests run: 1, Failures: 0, Errors: [1-9]',block): found[name]='failed'
            elif re.search(r'Tests run: 1, Failures: 0, Errors: 0, Skipped: 1',block): found[name]='skipped'
    return {group:{n:found.get(n,'not_run') for n in record[group]} for group in ('FAIL_TO_PASS','PASS_TO_PASS')},found

def classify(log,found):
    if re.search(r'cannot find symbol|cannot find .*UPPER_CASE_WITH_UNDERSCORES',log,re.I) and 'UPPER_CASE_WITH_UNDERSCORES' in log:return 'target_related_compilation_failure'
    if re.search(r'ClassNotFoundException: org\.apache\.maven\.surefire\.|ERR_MODULE_NOT_FOUND|Cannot find package|Could not resolve|Could not transfer|failed to download|network is unreachable|no matching package|failed to get .*dependency|Could not connect|UnknownHost|Temporary failure|offline mode|No such file or directory|command not found|Could not start Maven Daemon',log,re.I):return 'environment_failure'
    if any(v=='failed' for v in found.values()):return 'behavior_assertion_failure'
    if re.search(r'could not compile|COMPILATION ERROR|build failed|BUILD FAILURE',log,re.I):return 'compilation_or_build_failure_requires_inspection'
    return 'none' if found else 'tests_not_observed'

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-id',required=True);ap.add_argument('--gson-dependency-cache',type=Path);ap.add_argument('--gson-only',action='store_true');ap.add_argument('--instance-id',action='append');ap.add_argument('--image-map',type=Path);args=ap.parse_args()
    run=ROOT/'runs'/args.run_id;run.mkdir(exist_ok=False)
    tasks=json.loads((ROOT/'config/tasks.json').read_text())['tasks']
    image_map=json.loads(args.image_map.read_text()).get('images',{}) if args.image_map else {}
    image_map={k:(v.get('image_id') if isinstance(v,dict) else v) for k,v in image_map.items()}
    fixed={str(p):sha(p) for p in [ROOT/'config/tasks.json',ROOT/'manifests/input_manifest.json']}
    refs=json.loads((ROOT/'manifests/input_manifest.json').read_text())['referenced_files'];fixed.update({p:sha(p) for p in refs})
    write(run/'run_manifest.json',{'run_id':args.run_id,'started_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'network':'none','cpus':4,'memory':'8g','timeout_seconds_per_state':3600,'input_hashes':fixed})
    results=[]
    for task in tasks:
        iid=task['instance_id']
        if args.instance_id and iid not in args.instance_id:continue
        if args.gson_only and iid!='google__gson-2024':continue
        if args.image_map and not image_map.get(iid):
            # A requested experiment-image run must never silently fall back to
            # the official image for tasks without a successfully built variant.
            out=run/iid;out.mkdir(parents=True,exist_ok=True)
            write(out/'result.json',{'instance_id':iid,'status':'blocked_experiment_image_missing','valid_for_experiment_image_baseline':False,'error':'no experiment image mapping; official image fallback is prohibited'})
            continue
        from workspace_runner import load_task
        task,_=load_task(iid)
        case=Path(task['task_material_dir']);record=json.loads((case/'task_record.json').read_text());official=(case/'eval_script.sh').read_text()
        testcmd,script=evaluation_script(task)
        for state in ('base','gold'):
            out=run/iid/state;out.mkdir(parents=True);start=time.monotonic();cid=None;rc=None;err=None
            print(f'RUN {iid} {state}: {out / "execution.log"}',flush=True)
            result={'instance_id':iid,'state':state,'image_id':image_map.get(iid,task['image_id']),'official_image_id':task['image_id'],'expected_base':task['base_commit'],'gold_applied':state=='gold','patch_hashes':{n:sha(case/n) for n in ('gold.patch','test.patch')},'official_script_sha256':sha(case/'eval_script.sh'),'test_command':testcmd,'eval_type':record['eval_type'],'log_parser':record['log_parser']}
            (out/'adapted_eval.sh').write_text(script)
            def dx(*parts,timeout=60):
                x=command(['docker','exec',cid,*parts],timeout);return x
            def evidence(prefix):
                x=dx('git','-C',task['container_repository_path'],'--no-pager','diff','HEAD','--no-ext-diff','--no-textconv');(out/(prefix+'.diff')).write_text(x.stdout)
                x=dx('bash','-c','cd '+task['container_repository_path']+' && git status --porcelain=v1 && git diff --name-only HEAD | while IFS= read -r p; do test ! -f "$p" || sha256sum "$p"; done');(out/(prefix+'_files.txt')).write_text(x.stdout)
            try:
                test_image=image_map.get(iid,task['image_id'])
                x=command(['docker','create','--label','implementation-pilot.baseline='+args.run_id,'--label','implementation-pilot.case='+iid+'.'+state,'--network','none','--cpus','4','--memory','8g','--pids-limit','1024','--entrypoint','/bin/bash',test_image,'-c','sleep 7200']);
                if x.returncode:raise RuntimeError('container create failed: '+x.stderr)
                cid=x.stdout.strip();result['container_id']=cid
                x=command(['docker','start',cid]);
                if x.returncode:raise RuntimeError('container start failed: '+x.stderr)
                if iid=='google__gson-2024' and args.gson_dependency_cache:
                    cache=Path(args.gson_dependency_cache).resolve(); mf=json.loads((cache/'cache_manifest.json').read_text())
                    for item in mf['files']:
                        if item['path']=='cache_manifest.json':continue
                        fp=cache/item['path']
                        if not fp.is_file() or sha(fp)!=item['sha256'] or fp.stat().st_size!=item['size_bytes']:raise RuntimeError('Gson cache manifest mismatch: '+item['path'])
                        rcpath='/root/.m2/repository/'+item['path']
                        if Path(rcpath).name.endswith('.pom') and 'surefire-providers' not in rcpath:
                            art=Path(rcpath).name[:-4]
                            if 'surefire-junit4' in rcpath: art='surefire-junit4'
                            repo_dir=str(Path(rcpath).parent)
                            md=repo_dir+'/_remote.repositories'
                            x=command(['docker','exec',cid,'mkdir','-p',repo_dir])
                            if x.returncode:raise RuntimeError('Maven metadata directory creation failed: '+item['path'])
                            x=command(['docker','exec',cid,'bash','-c','touch "$2"; printf "%s>central=\\n" "$1" >> "$2"','bash',art+'.pom',md])
                            if x.returncode:raise RuntimeError('Maven provenance metadata update failed: '+item['path'])
                        x=command(['docker','exec',cid,'mkdir','-p',str(Path(rcpath).parent)])
                        if x.returncode:raise RuntimeError('cache directory creation failed: '+item['path'])
                        x=command(['docker','cp',str(fp),cid+':'+rcpath])
                        if x.returncode:raise RuntimeError('cache injection failed: '+item['path']+' '+x.stderr)
                    result['dependency_cache_manifest_sha256']=sha(cache/'cache_manifest.json');result['dependency_cache_file_count']=len(mf['files'])
                head=dx('git','-C',task['container_repository_path'],'rev-parse','HEAD');result['actual_head']=head.stdout.strip()
                if result['actual_head']!=task['base_commit']:raise RuntimeError('Base HEAD mismatch')
                evidence('initial')
                for name in ('test.patch', 'gold.patch') if state=='gold' else ('test.patch',):
                    command(['docker','cp',str(case/name),cid+':/tmp/'+name])
                if state=='gold':
                    x=dx('git','-C',task['container_repository_path'],'apply','/tmp/gold.patch');
                    if x.returncode:raise RuntimeError('gold apply: '+x.stderr)
                x=dx('git','-C',task['container_repository_path'],'apply','/tmp/test.patch')
                if x.returncode:raise RuntimeError('test apply: '+x.stderr)
                evidence('before')
                command(['docker','cp',str(out/'adapted_eval.sh'),cid+':/tmp/pilot-eval.sh'])
                with (out/'execution.log').open('w') as log:
                    proc=subprocess.Popen(['docker','exec',cid,'bash','/tmp/pilot-eval.sh'],stdout=log,stderr=subprocess.STDOUT)
                    try:rc=proc.wait(timeout=max(1,3600-(time.monotonic()-start)))
                    except subprocess.TimeoutExpired:
                        err='state timeout (3600 seconds)';command(['docker','kill',cid]);proc.wait(timeout=30)
                if not err:
                    evidence('after')
                    result['implementation_and_test_diff_unchanged']=(out/'before.diff').read_bytes()==(out/'after.diff').read_bytes()
                    if 'gson' in iid:
                        reportdir=out/'surefire-reports';x=command(['docker','cp',cid+':/testbed/gson/target/surefire-reports',str(reportdir)])
                        result['report_copy_exit_code']=x.returncode
            except Exception as e:err=type(e).__name__+': '+str(e)
            finally:
                if cid:
                    # Raw output is already durable; cleanup failure must not discard it.
                    try:
                        x=command(['docker','rm','-f',cid]);result['container_removed']=x.returncode==0
                        result['cleanup_error']=x.stderr if x.returncode else None
                    except Exception as cleanup:
                        result['container_removed']=False;result['cleanup_error']=type(cleanup).__name__+': '+str(cleanup)
            log=(out/'execution.log').read_text(errors='replace') if (out/'execution.log').exists() else ''
            tests,found=parse_tests(log,out/'surefire-reports',record);nature=classify(log,found)
            result.update({'exit_code':rc,'elapsed_seconds':round(time.monotonic()-start,2),'error':err,'tests':tests,'all_observed_tests':found,'failure_nature':nature,'pass_to_pass_applicability':'applicable' if record['PASS_TO_PASS'] else 'not_applicable','build_status':'failed' if nature in ('target_related_compilation_failure','environment_failure','compilation_or_build_failure_requires_inspection') else 'completed' if found else 'unknown','key_errors':[l for l in log.splitlines() if re.search(r'error|failed|cannot find|could not|BUILD FAILURE',l,re.I)][-40:]})
            write(out/'result.json',result);results.append(result);write(run/'summary.json',{'results':results,'input_hashes_unchanged':all(sha(p)==v for p,v in fixed.items())})
            print(f'DONE {iid} {state}: rc={rc} nature={nature} seconds={result["elapsed_seconds"]}',flush=True)
    return 0
if __name__=='__main__':raise SystemExit(main())
