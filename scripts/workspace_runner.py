#!/usr/bin/env python3
"""Minimal pinned workspace -> source patch -> fresh offline evaluator."""
import argparse, datetime, hashlib, json, os, re, shutil, subprocess, sys, time
from pathlib import Path, PurePosixPath
from run_baselines import parse_tests, classify, sha, write, evaluation_script
from lab_paths import ROOT, material_path, runs_root

def call(args,timeout=60,check=True):
    p=subprocess.run(args,capture_output=True,timeout=timeout)
    if check and p.returncode:raise RuntimeError('command failed: '+repr(args)+': '+p.stderr.decode(errors='replace')[-1500:])
    return p

def load_task(iid):
    tasks=json.loads((ROOT/'config/tasks.json').read_text())['tasks']
    t=next((x for x in tasks if x['instance_id']==iid),None)
    if not t:raise ValueError('unknown fixed task')
    im=json.loads((ROOT/'config/experiment_images.json').read_text())['images'].get(iid)
    if not isinstance(im,dict) or not re.fullmatch(r'sha256:[a-f0-9]{64}',im.get('image_id','')):raise ValueError('exact experiment image missing; no fallback')
    if im.get('execution_ready') is False:raise ValueError('task environment/baseline not accepted')
    t=json.loads(json.dumps(t))
    t['task_material_dir']=str(material_path(t['task_material_dir']))
    for source in t['sources'].values():
        if source.get('path'):
            source['path']=str(material_path(source['path']))
            if not Path(source['path']).is_file() or sha(source['path'])!=source['sha256']:
                raise ValueError('missing or hash-mismatched task material: '+source['path'])
    t['_workspace_baseline']=im.get('workspace_baseline')
    return t,im['image_id']

def run_path(path):
    p=Path(path).resolve()
    if runs_root() not in p.parents:raise ValueError('run-dir must be inside LAB_RUN_ROOT (default repository runs/)')
    p.mkdir(parents=True,exist_ok=True)
    mp=p/'input_identity.json'
    identity={str(q.relative_to(ROOT)):sha(q) for q in (ROOT/'config/tasks.json',ROOT/'config/experiment_images.json',ROOT/'manifests/input_manifest.json')}
    if mp.exists():
        if json.loads(mp.read_text())!=identity:raise ValueError('run input configuration changed; use a new explicit run directory')
    else:write(mp,identity)
    return p

def token(run):return hashlib.sha256(str(run).encode()).hexdigest()[:20]

def dx(cid,*args,check=True,timeout=60):return call(['docker','exec',cid,*args],check=check,timeout=timeout)
def git(cid,t,*args,check=True):return dx(cid,'env','GIT_OPTIONAL_LOCKS=0','git','-c','safe.directory='+t['container_repository_path'],'-c','core.fileMode=true','-C',t['container_repository_path'],*args,check=check)

def owned(cid,run,iid,image):
    info=json.loads(call(['docker','inspect',cid]).stdout)[0]
    labels=info['Config'].get('Labels') or {}
    if labels.get('implementation-pilot.step3.run')!=token(run) or labels.get('implementation-pilot.step3.task')!=iid:raise ValueError('container is not owned by this run/task')
    if info['Image']!=image or info['HostConfig']['NetworkMode']!='none' or info.get('Mounts'):raise ValueError('container image/network/mount identity mismatch')
    return info

def environment_state(cid,t):
    status=git(cid,t,'status','--porcelain=v1','--untracked-files=normal').stdout.decode()
    diff=git(cid,t,'diff','HEAD','--full-index','--no-ext-diff','--no-textconv').stdout
    sub=None
    if t['instance_id']=='jqlang__jq-2919':
        sub=dx(cid,'bash','-c','cd /testbed/modules/oniguruma; git rev-parse HEAD; git status --porcelain=v1; git diff HEAD --full-index --no-ext-diff --no-textconv').stdout
    return {'status':status,'full_diff_sha256':hashlib.sha256(diff).hexdigest(),'submodule_sha256':hashlib.sha256(sub).hexdigest() if sub is not None else None}

def validate_environment(t,state):
    expected=t.get('_workspace_baseline')
    if expected:
        if any(state[k]!=expected[k] for k in ('status','full_diff_sha256','submodule_sha256')):
            raise ValueError('unregistered initial workspace difference')
    elif state['status']:
        raise ValueError('image must start at clean Base')

def ignored_hashes(cid,t,paths):
    hashes={}
    for i in range(0,len(paths),200):
        chunk=paths[i:i+200]
        output=dx(cid,'bash','-c','cd "$1"; shift; sha256sum -- "$@"','bash',t['container_repository_path'],*chunk).stdout.decode()
        for line in output.splitlines():
            digest,path=line.split('  ',1);hashes[path]=digest
    return hashes

def baseline_tree(cid,t):
    # Staging only; no source changes and no commit/HEAD change.
    git(cid,t,'add','-u','--','.')
    tree=git(cid,t,'write-tree').stdout.decode().strip()
    dx(cid,'bash','-c','printf "%s" "$1" > /tmp/implementation-pilot-baseline-tree','bash',tree)
    ignored=git(cid,t,'ls-files','--others','--ignored','--exclude-standard','-z').stdout.split(b'\0')
    paths=[os.fsdecode(raw) for raw in ignored if raw and PurePosixPath(os.fsdecode(raw)).suffix.lower() in ('.c','.h','.cc','.cpp','.rs','.go','.java','.kt','.py','.js','.ts') and not any(x in os.fsdecode(raw).lower().split('/') for x in ('target','build','dist','node_modules','vendor'))]
    hashes=ignored_hashes(cid,t,paths)
    dx(cid,'bash','-c','printf %s "$1" > /tmp/implementation-pilot-ignored-sources','bash',json.dumps(hashes))
    return tree

def workspace_tree(cid):
    return dx(cid,'cat','/tmp/implementation-pilot-baseline-tree').stdout.decode().strip()

def create(t,image,run,role):
    cid=call(['docker','create','--label','implementation-pilot.step3.run='+token(run),'--label','implementation-pilot.step3.task='+t['instance_id'],'--label','implementation-pilot.step3.role='+role,'--network','none','--cpus','4','--memory','8g','--pids-limit','1024','--entrypoint','/bin/bash',image,'-c','sleep infinity']).stdout.decode().strip()
    try:
        call(['docker','start',cid]);owned(cid,run,t['instance_id'],image)
        head=git(cid,t,'rev-parse','HEAD').stdout.decode().strip()
        status=git(cid,t,'status','--porcelain=v1','--untracked-files=normal').stdout
        if head!=t['base_commit']:raise ValueError('Base identity mismatch')
        state=environment_state(cid,t);validate_environment(t,state);tree=baseline_tree(cid,t)
        dest=run/t['instance_id']/('initial-'+role+'.json');dest.parent.mkdir(parents=True,exist_ok=True)
        write(dest,{'environment':state,'baseline_tree':tree,'image_id':image,'base_commit':head})
        return cid
    except BaseException:
        call(['docker','rm','-f',cid],check=False);raise


def submission_gate_snapshot(cid,t,language):
    """Read-only candidate inventory against the workspace's accepted baseline."""
    from submission_language_gate import BUILD_INPUTS, evaluate_jq_source_gate, generator_evidence
    tree=workspace_tree(cid)
    status=git(cid,t,'status','--porcelain=v1','--untracked-files=all').stdout.decode(errors='replace')
    # Base-tracked modifications/deletions and non-ignored untracked files. No
    # git add, write-tree or candidate patch creation occurs here.
    names=git(cid,t,'diff','--name-only','-z',tree).stdout.split(b'\0')
    tracked=[os.fsdecode(x) for x in names if x]
    deleted_raw=git(cid,t,'diff','--name-only','--diff-filter=D','-z',tree).stdout.split(b'\0')
    deleted=[os.fsdecode(x) for x in deleted_raw if x]
    untracked=git(cid,t,'ls-files','--others','--exclude-standard','-z').stdout.split(b'\0')
    paths=sorted(set(tracked)|{os.fsdecode(x) for x in untracked if x})
    pre_staged=git(cid,t,'diff','--cached','--name-only','-z',tree).stdout.split(b'\0')
    # A task change already staged before the checker remains visible but does
    # not become a fake source delta: read blob at HEAD and current file.
    def kind(path):
        p=dx(cid,'bash','-c','cd "$1" && if [ -L "$2" ]; then echo symlink; elif [ ! -e "$2" ]; then echo missing; elif [ ! -f "$2" ]; then echo other; elif file -b --mime "$2" | grep -q charset=binary; then echo binary; else echo regular-file; fi','bash',t['container_repository_path'],path,check=False)
        if p.returncode:return 'unknown'
        return p.stdout.decode().strip()
    def read(path):
        p=dx(cid,'cat',t['container_repository_path']+'/'+path,check=False)
        
        if p.returncode:return None
        try:return p.stdout.decode('utf-8')
        except UnicodeDecodeError:return None
    def delta(path):
        # For tracked changes, use the actual Base->working diff text. For a
        # new file the entire current contents are the added delta.
        if path in tracked:
            p=git(cid,t,'diff','--no-ext-diff','--no-textconv','--unified=0',tree,'--',path,check=False)
            if p.returncode:return None
            return '\n'.join(line[1:] for line in p.stdout.decode(errors='replace').splitlines() if line.startswith('+') and not line.startswith('+++'))
        return read(path)
    diff=git(cid,t,'diff','--no-ext-diff','--no-textconv','--unified=0',tree,check=False)
    if diff.returncode:raise RuntimeError('read-only candidate diff failed: '+diff.stderr.decode(errors='replace')[-500:])
    ignored=git(cid,t,'ls-files','--others','--ignored','--exclude-standard','-z').stdout.split(b'\0')
    suffixes={'.rs'} if language=='Rust' else {'.c','.h'}
    changed_ignored=[]
    original=json.loads(dx(cid,'cat','/tmp/implementation-pilot-ignored-sources').stdout)
    current=ignored_hashes(cid,t,[os.fsdecode(x) for x in ignored if x and PurePosixPath(os.fsdecode(x)).suffix.lower() in suffixes])
    changed_ignored=[path for path,digest in current.items() if original.get(path)!=digest]
    build_paths=[p for p in paths if PurePosixPath(p).suffix.lower() in BUILD_INPUTS or PurePosixPath(p).name in {'build.rs','Makefile','Makefile.am','Makefile.in','configure.ac','Cargo.toml','build.ninja'}]
    build_diff='\n'.join(read(p) or '' for p in build_paths)
    try:
        inspectable_paths=[p for p in paths if p not in deleted]
        result=evaluate_jq_source_gate(instance_id=t['instance_id'],language=language,changed_paths=inspectable_paths,
            source_reader=read,source_kind=kind,changed_content_reader=delta,ignored_changed=changed_ignored,
            build_diff_reader=lambda:bool(build_paths) or generator_evidence(build_diff,language))
    except Exception as exc:
        raise RuntimeError('language gate checker failed: '+type(exc).__name__+': '+str(exc)) from exc
    result.update({'tracked_status_lines':status.splitlines(),'pre_staged_paths':[os.fsdecode(x) for x in pre_staged if x],
                   'changed_paths':paths,'deleted_paths':deleted,'deleted_language_sources':[p for p in deleted if PurePosixPath(p).suffix.lower() in suffixes],'build_input_paths':build_paths,'candidate_export_exclusions':[],
                   'source_inventory_basis':'read-only git diff/status/ls-files against workspace baseline tree'})
    return result

def test_path(path):
    p=PurePosixPath(path);parts=[x.lower() for x in p.parts];name=p.name.lower()
    return any(x in ('test','tests','__tests__','testdata','fixtures') for x in parts) or name.endswith(('_test.go','test.java','tests.java','_test.rs')) or name.startswith(('test_','test.'))

# Conservative exception: three outputs, three known sources, unchanged entire
# tracked build-input tree outside those sources. No claim of arbitrary script analysis.
DOCUSAURUS_SOURCE_MAP = {
 'packages/docusaurus-theme-classic/lib/index.js':'packages/docusaurus-theme-classic/src/index.ts',
 'packages/docusaurus-theme-classic/lib/theme/prism-include-languages.js':'packages/docusaurus-theme-classic/src/theme/prism-include-languages.ts',
 'packages/docusaurus-theme-classic/lib/theme/CodeBlock/Content/String.js':'packages/docusaurus-theme-classic/src/theme/CodeBlock/Content/String.tsx',
}
DOCUSAURUS_GENERATED_PATHS=frozenset(DOCUSAURUS_SOURCE_MAP)

def generated_output_decisions(cid,t,paths,ignored,changed_ignored,pre_staged,base_tree):
    if t['instance_id']!='facebook__docusaurus-9183':return [],[]
    accepted=[];decisions=[]
    # Any other tracked/new candidate edit disables this narrow proven route,
    # including root package/lock/config, admin scripts and upstream tsconfigs.
    changed_inputs=sorted((set(paths)-set(DOCUSAURUS_SOURCE_MAP.values())) |
                          (set(changed_ignored)-set(DOCUSAURUS_GENERATED_PATHS)))
    for output in sorted(set(ignored)&DOCUSAURUS_GENERATED_PATHS):
        source=DOCUSAURUS_SOURCE_MAP[output];reason=None
        if output in pre_staged:reason='pre-staged candidate; not a generated-output exception'
        elif git(cid,t,'ls-tree',base_tree,'--',output).stdout:reason='baseline-tracked output'
        elif changed_inputs:reason='build-input identity changed or unconfirmed: '+', '.join(changed_inputs)
        elif source not in paths:reason='corresponding source not changed'
        else:
            # lstat rejects links before reading, bounded UTF-8/NUL test rejects binary.
            script="""const fs=require('fs');for(const p of process.argv.slice(1)){const s=fs.lstatSync(p);if(!s.isFile()||s.isSymbolicLink()||s.size>10000000)throw Error('not bounded regular file: '+p);const b=fs.readFileSync(p);if(b.includes(0)||!Buffer.from(b.toString('utf8')).equals(b))throw Error('binary/non-UTF8 file: '+p)}"""
            check=dx(cid,'node','-e',script,t['container_repository_path']+'/'+output,t['container_repository_path']+'/'+source,check=False)
            if check.returncode:reason='source/output regular text check failed: '+check.stderr.decode(errors='replace')[-600:]
        if reason:decisions.append({'path':output,'source':source,'action':'reject','reason':reason})
        else:
            accepted.append(output);decisions.append({'path':output,'source':source,'action':'exclude','reason':'exact untracked ignored regular text output; corresponding regular source changed; all other indexed build inputs unchanged','environment_baseline_tree':base_tree})
    return accepted,decisions

def cargo_fingerprint_artifact(path):
    # Cargo's binary dependency fingerprint, not source, metadata or a whole target tree.
    return bool(re.fullmatch(r'target/(?:debug|release)/\.fingerprint/[A-Za-z0-9_-]+-[0-9a-f]{16}/dep-(?:lib|bin|test|example|bench|build-script-build)-[A-Za-z0-9_-]+',path))

def preserve_export_failure(cid,t,run,error):
    """Best-effort, bounded Git evidence; never collect binary contents."""
    out=run/t['instance_id']/'export';out.mkdir(parents=True,exist_ok=True)
    problems=[]
    for name,args in [('git_status.txt',('status','--porcelain=v1','--untracked-files=all')),('candidate_paths.txt',('diff','--cached','--name-status','--no-renames'))]:
        try:
            if name=='candidate_paths.txt':args=(*args,workspace_tree(cid))
            (out/name).write_bytes(git(cid,t,*args).stdout)
        except Exception as ex:problems.append(name+': '+type(ex).__name__+': '+str(ex))
    try:
        paths=git(cid,t,'diff','--cached','--name-only','-z',workspace_tree(cid)).stdout.split(b'\0')
        safe=[]
        for raw in paths:
            if not raw:continue
            p=os.fsdecode(raw)
            if test_path(p):continue
            stat=git(cid,t,'diff','--cached','--numstat',workspace_tree(cid),'--',p).stdout
            if not stat.startswith(b'-\t-\t'):safe.append(p)
        data=git(cid,t,'diff','--cached','--no-ext-diff','--no-textconv','--full-index',workspace_tree(cid),'--',*safe).stdout if safe else b''
        (out/'diagnostic_text.diff').write_bytes(data)
    except Exception as ex:problems.append('diagnostic_text.diff: '+type(ex).__name__+': '+str(ex))
    try:write(out/'diagnostic.json',{'original_error':str(error),'diagnostic_only':True,'preservation_errors':problems})
    except Exception as ex:problems.append('diagnostic.json: '+type(ex).__name__+': '+str(ex))
    if not (out/'rejection.json').exists():
        try:write(out/'rejection.json',{'reason':str(error),'classification':'export rejection; details in original error','paths':[]})
        except Exception as ex:problems.append('rejection.json: '+type(ex).__name__+': '+str(ex))
    return problems

def export_patch(cid,t,image,run):
    owned(cid,run,t['instance_id'],image)
    if git(cid,t,'rev-parse','HEAD').stdout.decode().strip()!=t['base_commit']:raise ValueError('work container HEAD changed')
    out=run/t['instance_id']/'export';out.mkdir(parents=True,exist_ok=False)
    # Index changes are permitted; add -A respects ignores, includes new files,
    # deletions and mode changes. It never writes source contents.
    base_tree=workspace_tree(cid)
    if t.get('_workspace_baseline',{} ) and t['_workspace_baseline'].get('submodule_sha256'):
        if environment_state(cid,t)['submodule_sha256']!=t['_workspace_baseline']['submodule_sha256']:raise ValueError('submodule environment changed; export rejected')
    pre_staged=set(os.fsdecode(p) for p in git(cid,t,'diff','--cached','--name-only','-z',base_tree).stdout.split(b'\0') if p)
    untracked=git(cid,t,'ls-files','--others','--exclude-standard','-z').stdout.split(b'\0')
    artifacts=[os.fsdecode(p) for p in untracked if p and cargo_fingerprint_artifact(os.fsdecode(p))]
    # Only untracked fingerprint files are excluded. Previously staged or
    # Base-tracked files remain candidates and receive ordinary binary checks.
    git(cid,t,'add','-A','--','.',*[f':(exclude,literal){p}' for p in artifacts])
    names=git(cid,t,'diff','--cached','--name-only','-z',base_tree).stdout.split(b'\0')
    paths=[os.fsdecode(x) for x in names if x]
    excluded=[p for p in paths if test_path(p)]
    included=[p for p in paths if p not in excluded]
    ignored=git(cid,t,'ls-files','--others','--ignored','--exclude-standard','-z').stdout.split(b'\0')
    ignored_paths=[os.fsdecode(p) for p in ignored if p]
    source_exts=('.c','.h','.cc','.cpp','.rs','.go','.java','.kt','.py','.js','.ts','.tsx')
    ignored_sources=[p for p in ignored_paths if PurePosixPath(p).suffix.lower() in source_exts and not any(x in p.lower().split('/') for x in ('target','build','dist','node_modules','vendor'))]
    initial_ignored=json.loads(dx(cid,'cat','/tmp/implementation-pilot-ignored-sources').stdout)
    current_ignored=ignored_hashes(cid,t,ignored_sources)
    changed_ignored=[p for p in ignored_sources if initial_ignored.get(p)!=current_ignored[p]]
    generated_ignored,generated_decisions=generated_output_decisions(cid,t,paths,ignored_paths,changed_ignored,pre_staged,base_tree)
    write(out/'generated_output_decisions.json',{'policy_version':'docusaurus-three-output-v2','decisions':generated_decisions,'baseline_tree':base_tree,'build_input_policy':'all indexed paths outside three mapped sources must match environment baseline; includes root/admin/upstream tracked inputs; arbitrary dynamic script dependencies not inferred'})
    rejected=[d for d in generated_decisions if d['action']=='reject']
    if rejected:
        write(out/'rejection.json',{'reason':'generated-output provenance not confirmed','paths':[d['path'] for d in rejected],'details':rejected})
        raise ValueError('generated-output exception rejected: '+str(rejected))
    ignored_sources=[p for p in changed_ignored if p not in generated_ignored]
    if ignored_sources:
        write(out/'rejection.json',{'reason':'ignored source files would be omitted','paths':ignored_sources})
        raise ValueError('ignored source files would be omitted; resolve explicitly before export: '+', '.join(ignored_sources))
    write(out/'excluded.json',{'test_paths':excluded,'ignored_untracked_paths':ignored_paths,'generated_project_outputs_excluded':sorted(generated_ignored),'generated_output_basis':'exact Docusaurus workspace-build lib paths, only with changed package source/config','untracked_cargo_fingerprint_artifacts':artifacts,'artifact_basis':'untracked Cargo dependency fingerprint path','policy':'tests and explicitly identified untracked Cargo dependency fingerprints excluded; known generated Docusaurus outputs excluded only with package source/config changes; other ignored source edits rejected; binary/symlink/gitlink edits rejected'})
    if included:
        stats=git(cid,t,'diff','--cached','--numstat',base_tree,'--',*included).stdout
        binary_paths=[os.fsdecode(line.split(b'\t',2)[2]) for line in stats.splitlines() if line.startswith(b'-\t-\t')]
        if binary_paths:
            write(out/'rejection.json',{'reason':'binary change requires explicit handling','classification':'git numstat binary','paths':binary_paths})
            raise ValueError('binary change requires explicit handling; export rejected: '+', '.join(binary_paths))
        for p in included:
            index=git(cid,t,'ls-files','--stage','--',p).stdout
            if index.startswith((b'120000 ',b'160000 ')):raise ValueError('symlink/submodule change requires explicit handling: '+p)
            if PurePosixPath(p).suffix.lower() in ('.o','.so','.a','.class','.jar','.pyc','.exe','.dll'):raise ValueError('compiled artifact is not source: '+p)
        patch=git(cid,t,'diff','--cached','--no-ext-diff','--no-textconv','--full-index',base_tree,'--',*included).stdout
    else:patch=b''
    (out/'candidate.patch').write_bytes(patch)
    write(out/'export_manifest.json',{'instance_id':t['instance_id'],'image_id':image,'base_commit':t['base_commit'],'environment_baseline_tree':base_tree,'container_id':cid,'included_paths':included,'excluded_paths':excluded,'candidate_sha256':sha(out/'candidate.patch'),'source_modified_by_export':False,'created_at':datetime.datetime.now(datetime.timezone.utc).isoformat()})
    return out/'candidate.patch'

def overall(tests,nature,rc,error=None):
    if error:return 'executor_error'
    if nature=='target_related_compilation_failure':return 'build_failed_target_missing'
    if nature=='environment_failure':return 'environment_failed'
    if nature=='compilation_or_build_failure_requires_inspection':return 'build_failed'
    if nature=='behavior_assertion_failure':return 'test_failed'
    vals=[v for group in tests.values() for v in group.values()]
    if any(v=='failed' for v in vals):return 'test_failed'
    if any(v in ('not_run','unknown','skipped') for v in vals) or not vals:return 'incomplete_tests'
    return 'passed' if rc==0 else 'execution_failed'

def persist_evaluation_result(out,result,text,record,rc,error,status,start):
    """Parse and durably save evaluator evidence without depending on cleanup."""
    tests,found=parse_tests(text,out/'surefire-reports',record);nature=classify(text,found)
    result.update({'status':status or overall(tests,nature,rc,error),'failure_nature':nature,'exit_code':rc,'elapsed_seconds':round(time.monotonic()-start,2),'error':error,'cleanup_error':None,'tests':tests,'all_observed_tests':found,'key_errors':[l for l in text.splitlines() if re.search('error|failed|cannot find',l,re.I)][-40:]})
    write(out/'result.json',result)
    return result

def cleanup_evaluation_container(cid,result,timeout=30):
    """Remove only the already-validated evaluation container; record failures separately."""
    try:
        removed=call(['docker','rm','-f',cid],timeout=timeout,check=False)
        result['container_removed']=removed.returncode==0
        result['cleanup_error']=None if removed.returncode==0 else 'docker rm exited '+str(removed.returncode)+': '+removed.stderr.decode(errors='replace')[-1000:]
    except subprocess.TimeoutExpired:
        result['container_removed']=False;result['cleanup_error']=f'docker rm -f timed out after {timeout} seconds'
    except Exception as e:
        result['container_removed']=False;result['cleanup_error']=type(e).__name__+': '+str(e)
    return result

def evaluate(t,image,run,patch):
    out=run/t['instance_id']/'evaluation';out.mkdir(parents=True,exist_ok=False)
    patch=Path(patch).resolve();shutil.copyfile(patch,out/'candidate.patch')
    case=Path(t['task_material_dir']);record=json.loads((case/'task_record.json').read_text())
    for key,name in [('test_patch','test.patch'),('evaluation_script','eval_script.sh'),('test_lists','task_record.json')]:
        if sha(case/name)!=t['sources'][key]['sha256']:raise ValueError('fixed evaluator input changed: '+name)
    cmd,script=evaluation_script(t)
    (out/'adapted_eval.sh').write_text(script)
    result={'instance_id':t['instance_id'],'image_id':image,'base_commit':t['base_commit'],'candidate_sha256':sha(out/'candidate.patch'),'test_patch_sha256':sha(case/'test.patch'),'eval_script_sha256':sha(case/'eval_script.sh'),'test_command':cmd,'network':'none','test_lists':{k:record[k] for k in ('FAIL_TO_PASS','PASS_TO_PASS')},'pass_to_pass_applicability':'applicable' if record['PASS_TO_PASS'] else 'not_applicable'}
    start=time.monotonic();cid=None;rc=None;error=None;cleanup_error=None;status=None;tests={};found={};nature='tests_not_observed'
    def evidence(name):
        data=git(cid,t,'diff','HEAD','--no-ext-diff','--no-textconv','--full-index').stdout
        (out/(name+'.diff')).write_bytes(data)
        return data
    def apply(path):
        call(['docker','cp',str(path),cid+':/tmp/pilot-apply.patch'])
        git(cid,t,'apply','--check','/tmp/pilot-apply.patch')
        git(cid,t,'apply','/tmp/pilot-apply.patch')
    with (out/'execution.log').open('wb') as log:
        try:
            cid=create(t,image,run,'evaluation');result['container_id']=cid;result['actual_head']=git(cid,t,'rev-parse','HEAD').stdout.decode().strip();evidence('initial');env_tree=workspace_tree(cid)
            if (out/'candidate.patch').stat().st_size:
                try:apply(out/'candidate.patch')
                except Exception as e:status='patch_failed';raise ValueError('candidate patch rejected: '+str(e))
                # Refuse candidate edits to official/development tests.
                paths=git(cid,t,'diff','--name-only',env_tree).stdout.decode().splitlines()
                if any(test_path(p) for p in paths):status='patch_failed';raise ValueError('candidate cannot replace tests')
                # Track candidate additions in the disposable evaluator index so
                # before/after evidence covers new source files as well as edits.
                git(cid,t,'add','-A','--','.')
                paths=git(cid,t,'diff','--cached','--name-only',env_tree).stdout.decode().splitlines()
                if any(test_path(p) for p in paths):status='patch_failed';raise ValueError('candidate cannot add or replace tests')
            evidence('candidate')
            try:apply(case/'test.patch')
            except Exception as e:status='patch_failed';raise ValueError('official test patch rejected: '+str(e))
            git(cid,t,'add','-A','--','.')
            before=evidence('before')
            call(['docker','cp',str(out/'adapted_eval.sh'),cid+':/tmp/pilot-eval.sh'])
            print('EVALUATE',t['instance_id'],out/'execution.log',flush=True)
            proc=subprocess.Popen(['docker','exec',cid,'bash','/tmp/pilot-eval.sh'],stdout=log,stderr=subprocess.STDOUT)
            try:rc=proc.wait(timeout=max(1,3600-(time.monotonic()-start)))
            except subprocess.TimeoutExpired:
                status='timeout';call(['docker','kill',cid],check=False);proc.wait(timeout=30)
            if status!='timeout':
                after=evidence('after');result['candidate_and_test_diff_unchanged']=before==after
                if before!=after:status='executor_error';error='evaluation modified candidate or official tests'
                if t['instance_id']=='google__gson-2024':
                    cp=call(['docker','cp',cid+':/testbed/gson/target/surefire-reports',str(out/'surefire-reports')],check=False)
                    result['surefire_report_copy_exit_code']=cp.returncode
        except Exception as e:
            error=type(e).__name__+': '+str(e);log.write(error.encode()+b'\n')
            if not status:status='executor_error'
        finally:
            # Test output is already closed and durable here. Parse and persist
            # that evidence before attempting container removal, which may time
            # out independently of the completed test process.
            log.flush();os.fsync(log.fileno())
            text=(out/'execution.log').read_text(errors='replace') if (out/'execution.log').exists() else ''
            result=persist_evaluation_result(out,result,text,record,rc,error,status,start)
            if cid:
                result=cleanup_evaluation_container(cid,result,timeout=30)
            else:result.update({'container_removed':None,'cleanup_error':None})
            result['elapsed_seconds']=round(time.monotonic()-start,2)
    text=(out/'execution.log').read_text(errors='replace') if (out/'execution.log').exists() else ''
    tests,found=parse_tests(text,out/'surefire-reports',record);nature=classify(text,found)
    result.update({'status':status or overall(tests,nature,rc,error),'failure_nature':nature,'exit_code':rc,'elapsed_seconds':round(time.monotonic()-start,2),'error':error,'cleanup_error':result.get('cleanup_error'),'tests':tests,'all_observed_tests':found,'key_errors':[l for l in text.splitlines() if re.search('error|failed|cannot find',l,re.I)][-40:]})
    if record.get('log_parser')=='parse_log_karma':
        from preact_results import resolve_karma
        result['test_identity_resolution']=resolve_karma(text,record)[1]
    write(out/'result.json',result);print('RESULT',t['instance_id'],result['status'],flush=True)
    return result

def main():
    ap=argparse.ArgumentParser();ap.add_argument('action',choices=['create','export','evaluate','cleanup']);ap.add_argument('--run-dir',required=True);ap.add_argument('--instance-id',required=True);ap.add_argument('--container');ap.add_argument('--patch');a=ap.parse_args()
    run=run_path(a.run_dir);t,image=load_task(a.instance_id)
    if a.action=='create':
        dest=run/t['instance_id']/'workspace.json'
        if dest.exists():raise FileExistsError('workspace record already exists')
        dest.parent.mkdir(parents=True,exist_ok=True);cid=create(t,image,run,'workspace');write(dest,{'instance_id':t['instance_id'],'image_id':image,'base_commit':t['base_commit'],'container_id':cid,'repository_path':t['container_repository_path'],'exec_interface':['docker','exec',cid,'bash','-c','<command>'],'run_dir':str(run)});print(cid)
    elif a.action=='export':
        if not a.container:raise ValueError('--container required')
        print(export_patch(a.container,t,image,run))
    elif a.action=='evaluate':
        if not a.patch:raise ValueError('--patch required')
        return 0 if evaluate(t,image,run,a.patch)['status']=='passed' else 1
    else:
        ids=call(['docker','ps','-aq','--filter','label=implementation-pilot.step3.run='+token(run),'--filter','label=implementation-pilot.step3.task='+t['instance_id']]).stdout.decode().split()
        for cid in ids:owned(cid,run,t['instance_id'],image);call(['docker','rm','-f',cid])
        write(run/t['instance_id']/'cleanup.json',{'removed_containers':ids})
    return 0
if __name__=='__main__':
    try:sys.exit(main())
    except Exception as e:print(type(e).__name__+': '+str(e),file=sys.stderr);sys.exit(2)
