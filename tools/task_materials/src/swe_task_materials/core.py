from __future__ import annotations
import csv, hashlib, json, os, re, shlex, stat, subprocess, tempfile, time
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any
import pyarrow.parquet as pq

EXPECTED_RAW_SHA256='92abca7cb527b41a9f66d03a26ce441ff7319e3a49f985998fd56be4bb9b08b2'
REQUIRED={'instance_id','repo','base_commit','image','patch','test_patch','problem_statement','hints_text','eval_script'}

def sha256_file(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()

def read_rows(path): return pq.read_table(path).to_pylist()
def load_csv(path):
    with open(path,newline='',encoding='utf-8') as f: return list(csv.DictReader(f))

def select_tasks(dataset_file,candidate_csv,review_csv,output_dir,expected_count=40,force=False):
    root=Path(output_dir); root.mkdir(parents=True,exist_ok=True); out=root/'inputs'; out.mkdir(exist_ok=True)
    selected_path=out/'selected_tasks.csv'; manifest_path=out/'selection_manifest.json'
    hashes={'dataset':sha256_file(dataset_file),'candidates':sha256_file(candidate_csv),'review':sha256_file(review_csv)}
    if selected_path.exists() and manifest_path.exists() and not force:
        old=json.loads(manifest_path.read_text())
        if old.get('source_hashes')!=hashes: raise ValueError('selection inputs changed; use --force to create a new selection version')
        return old
    candidates=load_csv(candidate_csv); reviews=load_csv(review_csv)
    cids=[r.get('instance_id','') for r in candidates]; rids={r.get('instance_id','') for r in reviews}
    if len(cids)!=len(set(cids)): raise ValueError('feature candidate input contains duplicate instance_id')
    rows=read_rows(dataset_file); byid={r['instance_id']:r for r in rows}
    if len(byid)!=len(rows): raise ValueError('dataset contains duplicate instance_id')
    unknown=(set(cids)|rids)-set(byid)
    if unknown: raise ValueError(f'input result contains unknown dataset IDs: {sorted(unknown)[:10]}')
    wanted=set(cids)-rids; chosen=[r for r in rows if r['instance_id'] in wanted]
    if len(chosen)!=len(wanted): raise ValueError('selected IDs are not unique')
    if len(chosen)!=expected_count: raise ValueError(f'selection count {len(chosen)} differs from expected {expected_count}; online collection prohibited')
    cat={r['instance_id']:r for r in candidates}
    output=[]
    for r in chosen:
        output.append({'instance_id':r['instance_id'],'repo':r['repo'],'base_commit':r['base_commit'],'image':r['image'],'first_round_category':cat[r['instance_id']].get('task_category',''),'first_round_source':str(Path(candidate_csv).resolve()),'candidate_source_sha256':hashes['candidates'],'review_source':str(Path(review_csv).resolve()),'review_source_sha256':hashes['review']})
    temp=selected_path.with_name('.selected_tasks.csv.tmp')
    fields=list(output[0]) if output else ['instance_id']
    with temp.open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(output)
    os.replace(temp,selected_path)
    manifest={'selection_rule':'feature_candidate_ids - review_queue_ids','expected_count':expected_count,'selected_count':len(output),'source_hashes':hashes,'dataset_order_preserved':True,'unique_instance_ids':len({x['instance_id'] for x in output}),'tool_version':'0.1.0','generated_at':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'selected_tasks_sha256':sha256_file(selected_path)}
    manifest_path.write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+'\n')
    return manifest

def parse_patch(patch,source):
    """Parse unified diff file/hunk records conservatively; never applies a patch."""
    lines=(patch or '').splitlines(); files=[]; warnings=[]; cur=None; hunk=None
    def finish_hunk():
        nonlocal hunk
        if hunk is not None and cur is not None:
            cur['hunks'].append(hunk); hunk=None
    def finish_file():
        nonlocal cur
        finish_hunk()
        if cur is not None: files.append(cur); cur=None
    for line in lines:
        if line.startswith('diff --git '):
            finish_file()
            try:
                toks=shlex.split(line[len('diff --git '):],posix=True)
                if len(toks)!=2: raise ValueError
                old,new=toks
                cur={'source':source,'old_path':old[2:] if old.startswith('a/') else old,'new_path':new[2:] if new.startswith('b/') else new,'change_type':'modified','added_lines':0,'deleted_lines':0,'hunks':[],'binary':False,'warnings':[]}
            except ValueError:
                cur={'source':source,'old_path':None,'new_path':None,'change_type':'unknown','added_lines':0,'deleted_lines':0,'hunks':[],'binary':False,'warnings':['unparseable diff --git paths']}; warnings.append('unparseable diff --git paths')
        elif cur is None:
            if line: warnings.append('content before first diff header')
        elif line.startswith('rename from '): cur['old_path']=line[len('rename from '):]; cur['change_type']='renamed'
        elif line.startswith('rename to '): cur['new_path']=line[len('rename to '):]; cur['change_type']='renamed'
        elif line.startswith('new file mode '): cur['change_type']='added'
        elif line.startswith('deleted file mode '): cur['change_type']='deleted'
        elif line.startswith('--- '):
            value=_diff_path(line[4:]); cur['old_path']=None if value=='/dev/null' else value.removeprefix('a/')
            if value=='/dev/null': cur['change_type']='added'
        elif line.startswith('+++ '):
            value=_diff_path(line[4:]); cur['new_path']=None if value=='/dev/null' else value.removeprefix('b/')
            if value=='/dev/null': cur['change_type']='deleted'
        elif line.startswith('similarity index '): pass
        elif line.startswith('GIT binary patch') or line.startswith('Binary files '): cur['binary']=True
        elif line.startswith('@@'):
            finish_hunk()
            m=re.match(r'@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@',line)
            if m: hunk={'old_start':int(m.group(1)),'old_count':int(m.group(2) or 1),'new_start':int(m.group(3)),'new_count':int(m.group(4) or 1),'header':line}
            else: hunk={'header':line,'warning':'unparseable hunk range'}; cur['warnings'].append('unparseable hunk range')
        elif line=='\\ No newline at end of file':
            if hunk is not None: hunk['no_newline_at_end']=True
        elif hunk is not None:
            if line.startswith('+') and not line.startswith('+++'): cur['added_lines']+=1
            elif line.startswith('-') and not line.startswith('---'): cur['deleted_lines']+=1
        elif line and not line.startswith(('index ','old mode ','new mode ','similarity index ')):
            pass
    finish_file()
    for f in files:
        if f['change_type']=='modified' and f['old_path'] is None: f['change_type']='added'
        elif f['change_type']=='modified' and f['new_path'] is None: f['change_type']='deleted'
        f['binary']=bool(f['binary'])
    return {'source':source,'files':files,'warnings':warnings,'raw_sha256':hashlib.sha256((patch or '').encode()).hexdigest()}

def _diff_path(text):
    text=text.split('\t',1)[0].strip()
    if text.startswith('"'):
        try:
            parts=shlex.split(text,posix=True)
            if len(parts)==1: return parts[0]
        except ValueError: pass
        return text
    return text

def safe_case_dir(run_dir,instance_id):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+',instance_id): raise ValueError('unsafe instance_id')
    root=Path(run_dir).resolve(); p=(root/'cases'/instance_id).resolve()
    if root not in p.parents: raise ValueError('task path escapes run directory')
    return p

def extract_task(row,case_dir):
    p=Path(case_dir); p.mkdir(parents=True,exist_ok=True)
    outputs={'task_record.json':json.dumps(row,ensure_ascii=False,indent=2,default=str)+'\n','problem_statement.md':str(row.get('problem_statement') or ''),'hints_text.md':str(row.get('hints_text') or ''),'gold.patch':str(row.get('patch') or ''),'test.patch':str(row.get('test_patch') or ''),'eval_script.sh':str(row.get('eval_script') or '')}
    for name,data in outputs.items():
        target=p/name
        if target.exists():
            if target.read_bytes()==data.encode(): continue
            raise FileExistsError(f'refusing to overwrite different existing artifact: {target}')
        target.write_bytes(data.encode())
    parsed={'implementation':parse_patch(row.get('patch',''),'patch'),'tests':parse_patch(row.get('test_patch',''),'test_patch')}
    patch_path=p/'patch_files.json'; patch_json=json.dumps(parsed,indent=2,ensure_ascii=False)+'\n'
    if patch_path.exists():
        try:
            previous=json.loads(patch_path.read_text())
            for section in ('implementation','tests'):
                prev={(f.get('old_path'),f.get('new_path')):f.get('base_path_exists') for f in previous.get(section,{}).get('files',[])}
                for f in parsed[section]['files']:
                    value=prev.get((f.get('old_path'),f.get('new_path')))
                    if value is not None: f['base_path_exists']=value
            patch_json=json.dumps(parsed,indent=2,ensure_ascii=False)+'\n'
        except Exception: pass
    patch_path.write_text(patch_json)
    return parsed

def path_within(root,path):
    root=Path(root).resolve(); p=(root/path).resolve(strict=False)
    return p==root or root in p.parents

def inventory_and_tree(repo_dir,max_depth=5,max_entries=10000):
    root=Path(repo_dir).resolve(); records=[]; entries=[]; omitted=0
    for current,dirs,files in os.walk(root,followlinks=False):
        base=Path(current)
        symlink_dirs=sorted(d for d in dirs if (base/d).is_symlink())
        dirs[:]=sorted(d for d in dirs if d!='.git' and d not in symlink_dirs)
        relbase=base.relative_to(root); depth=len(relbase.parts)
        if depth>=max_depth: dirs[:]=[]
        for name in sorted(dirs+files+symlink_dirs):
            p=base/name; rel=p.relative_to(root).as_posix()
            if len(entries)<max_entries: entries.append((depth,rel,p.is_dir()))
            else: omitted+=1
            try: st=p.lstat()
            except OSError: continue
            symlink=stat.S_ISLNK(st.st_mode)
            tracked=False
            if not symlink:
                cp=subprocess.run(['git','-C',str(root),'ls-files','--error-unmatch','--',rel],capture_output=True,text=True)
                tracked=cp.returncode==0
            records.append({'path':rel,'file_type':'symlink' if symlink else 'directory' if p.is_dir() else 'file','size_bytes':None if symlink or p.is_dir() else st.st_size,'is_symlink':symlink,'tracked':tracked,'inventory_source':'filesystem+git'})
    tree=[]
    for depth,rel,isdir in entries:
        tree.append('  '*depth+Path(rel).name+('/' if isdir else ''))
    return records,'\n'.join(tree)+'\n',{'tree_entries_omitted':omitted,'max_depth':max_depth,'max_entries':max_entries}

def probe_docker(image,repo_name,base_commit,run_dir,timeout=900,offline=False,instance_id=None):
    label='swe-task-materials.run='+Path(run_dir).name
    info=subprocess.run(['docker','image','inspect',image],capture_output=True,text=True,timeout=30)
    if info.returncode: return {'source_status':'unavailable','base_verification_status':'not_checked','environment_status':'image_missing','error':info.stderr.strip()[:500],'image_ref':image}
    meta=json.loads(info.stdout)[0]
    create=['docker','create','--label',label,'--network','none','--read-only','--tmpfs','/tmp:rw,noexec,nosuid,size=256m','--cpus','2','--memory','4g','--pids-limit','256','--entrypoint','/bin/sh',image,'-c','sleep 300']
    c=subprocess.run(create,capture_output=True,text=True,timeout=timeout)
    if c.returncode: return {'source_status':'unavailable','base_verification_status':'not_checked','environment_status':'container_create_failed','error':c.stderr.strip()[:500],'image_ref':image,'image_id':meta.get('Id')}
    cid=c.stdout.strip()
    try:
        subprocess.run(['docker','start',cid],capture_output=True,text=True,timeout=timeout,check=True)
        # Probe common locations but do not assume /testbed. No repository modifications occur.
        probe="for d in /testbed /workspace /workspaces /repo /root; do [ -d \"$d/.git\" ] && echo \"$d/.git\"; done; find / -maxdepth 4 -type d -name .git -print 2>/dev/null | head -20"
        r=subprocess.run(['docker','exec',cid,'/bin/sh','-c',probe],capture_output=True,text=True,timeout=60)
        candidates=[Path(x.strip()).parent for x in r.stdout.splitlines() if x.strip().endswith('/.git')]
        if not candidates:
            return {'source_status':'unavailable','base_verification_status':'failed','environment_status':'repository_not_found','image_ref':image,'image_id':meta.get('Id'),'repo_candidates':r.stdout.splitlines()}
        repo=str(candidates[0]); git=lambda *args: subprocess.run(['docker','exec',cid,'git','-C',repo,*args],capture_output=True,text=True,timeout=30)
        head=git('rev-parse','HEAD').stdout.strip(); status=git('status','--porcelain').stdout
        verify='matched' if head==base_commit else 'mismatch'
        record={'source_status':'available','base_verification_status':verify,'environment_status':'image_inspected','image_ref':image,'image_id':meta.get('Id'),'repo_digests':meta.get('RepoDigests',[]),'os':meta.get('Os'),'architecture':meta.get('Architecture'),'working_dir':meta.get('Config',{}).get('WorkingDir'),'entrypoint':meta.get('Config',{}).get('Entrypoint'),'cmd':meta.get('Config',{}).get('Cmd'),'repository_path':repo,'head':head,'worktree_clean':not bool(status),'git_status_porcelain':status[:2000]}
        if verify=='matched':
            # Collect metadata inside the container. Host code never treats a
            # container path as a host path, and find does not follow symlinks.
            cmd="find -P . -mindepth 1 -path './.git' -prune -o -printf '%y\\t%s\\t%P\\0'"
            found=subprocess.run(['docker','exec',cid,'find','-P',repo,'-mindepth','1','-path',repo+'/.git','-prune','-o','-printf','%y\\t%s\\t%P\\0'],capture_output=True,timeout=timeout)
            if found.returncode:
                record['inventory_status']='failed'; record['inventory_error']=found.stderr.decode(errors='replace')[-500:]
            else:
                tracked_out=subprocess.run(['docker','exec',cid,'git','-C',repo,'ls-files','-z'],capture_output=True,timeout=timeout)
                tracked=set(x.decode(errors='surrogateescape') for x in tracked_out.stdout.split(b'\0') if x)
                records=[]
                for entry in found.stdout.split(b'\0'):
                    if not entry: continue
                    try: typ,size,rel=entry.decode(errors='surrogateescape').split('\t',2)
                    except ValueError: continue
                    records.append({'path':rel,'file_type':{'f':'file','d':'directory','l':'symlink'}.get(typ,'other'),'size_bytes':int(size) if typ=='f' else None,'is_symlink':typ=='l','tracked':rel in tracked,'inventory_source':'container filesystem+git'})
                patch_meta=Path(run_dir)/'cases'/(instance_id or repo_name)/'patch_files.json'
                if patch_meta.exists():
                    try:
                        changes=json.loads(patch_meta.read_text())
                        for section in ('implementation','tests'):
                            for file_record in changes[section]['files']:
                                checks={}
                                for relpath in (file_record.get('new_path'),file_record.get('old_path')):
                                    pp=PurePosixPath(relpath) if relpath else None
                                    if pp and not pp.is_absolute() and '..' not in pp.parts:
                                        remote=str(PurePosixPath(repo)/pp)
                                        check=subprocess.run(['docker','exec',cid,'test','-e',remote],capture_output=True,timeout=15)
                                        checks[relpath]=check.returncode==0
                                file_record['base_path_exists']=checks
                        patch_meta.write_text(json.dumps(changes,ensure_ascii=False,indent=2)+'\n')
                    except Exception as e:
                        record['patch_path_check_warning']=type(e).__name__
                record['_inventory_records']=records
                depth=5; limit=10000; shown=[]; omitted=0
                for x in records:
                    dep=len(PurePosixPath(x['path']).parts)-1
                    if dep>depth: continue
                    if len(shown)<limit: shown.append('  '*dep+PurePosixPath(x['path']).name+('/' if x['file_type']=='directory' else ''))
                    else: omitted+=1
                record['_directory_tree']='\n'.join(shown)+'\n'; record['file_count']=len(records); record['tree_limits']={'tree_entries_omitted':omitted,'max_depth':depth,'max_entries':limit}
                record['inventory_status']='complete'
        return record
    finally:
        subprocess.run(['docker','rm','-f',cid],capture_output=True,text=True,timeout=30)

def collect_git(repo,base_commit,cache_root,timeout=900,url_template='https://github.com/{repo}.git'):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repo): raise ValueError('invalid repo field')
    url=url_template.format(repo=repo); bare=Path(cache_root)/(hashlib.sha256(url.encode()).hexdigest()[:16]+'.git')
    bare.parent.mkdir(parents=True,exist_ok=True)
    if not bare.exists():
        r=subprocess.run(['git','-c','core.hooksPath=/dev/null','clone','--bare','--filter=blob:none','--no-tags',url,str(bare)],capture_output=True,text=True,timeout=timeout)
        if r.returncode: return {'source_status':'unavailable','base_verification_status':'not_checked','environment_status':'git_clone_failed','source_url':url,'error':r.stderr[-1000:]}
    fetch=subprocess.run(['git','-C',str(bare),'-c','core.hooksPath=/dev/null','fetch','--no-tags','origin',base_commit],capture_output=True,text=True,timeout=timeout)
    if fetch.returncode: return {'source_status':'unavailable','base_verification_status':'not_checked','environment_status':'base_fetch_failed','source_url':url,'error':fetch.stderr[-1000:]}
    work=Path(cache_root)/'worktrees'/hashlib.sha256((repo+base_commit).encode()).hexdigest()[:20]
    work.parent.mkdir(parents=True,exist_ok=True)
    add=subprocess.run(['git','-C',str(bare),'worktree','add','--detach',str(work),base_commit],capture_output=True,text=True,timeout=timeout)
    if add.returncode and not work.exists(): return {'source_status':'available','base_verification_status':'failed','environment_status':'worktree_failed','source_url':url,'error':add.stderr[-1000:]}
    head=subprocess.run(['git','-C',str(work),'rev-parse','HEAD'],capture_output=True,text=True,timeout=30).stdout.strip()
    status=subprocess.run(['git','-C',str(work),'status','--porcelain'],capture_output=True,text=True,timeout=30).stdout

def create_run(project_dir,selection_manifest,config):
    rid=time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())+'-'+hashlib.sha256(os.urandom(16)).hexdigest()[:8]
    run=Path(project_dir)/'runs'/rid; run.mkdir(parents=True)
    manifest={'run_id':rid,'tool_version':'0.1.1','selection_manifest_sha256':sha256_file(selection_manifest),'selected_tasks_sha256':sha256_file(Path(project_dir)/'inputs/selected_tasks.csv'),'config_sha256':hashlib.sha256(Path(config).read_bytes()).hexdigest(),'started_at':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'status':'planned'}
    (run/'run_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    return run,manifest

def extract_selected(dataset_file,selected_csv,run_dir):
    rows=read_rows(dataset_file); byid={r['instance_id']:r for r in rows}; selected=load_csv(selected_csv)
    run=Path(run_dir); run.mkdir(parents=True,exist_ok=True); results=[]
    for item in selected:
        iid=item['instance_id']; row=byid.get(iid)
        if row is None: raise ValueError(f'selected instance_id absent from dataset: {iid}')
        case=safe_case_dir(run,iid)
        patch_info=extract_task(row,case)
        inventory={'status':'not_collected','warning':'Base repository has not been acquired'}
        manifest={'instance_id':iid,'status':'materials_extracted','tool_version':'0.1.0','input_row_sha256':hashlib.sha256(json.dumps(row,ensure_ascii=False,sort_keys=True,default=str).encode()).hexdigest(),'patch_warnings':patch_info,'artifacts':{}}
        for p in case.iterdir():
            if p.is_file(): manifest['artifacts'][p.name]={'size_bytes':p.stat().st_size,'sha256':sha256_file(p)}
        (case/'collection_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
        results.append({'instance_id':iid,'repo':row['repo'],'base_commit':row['base_commit'],'status':'materials_extracted','source_status':'not_attempted','base_verification_status':'not_attempted','environment_status':'not_attempted','warnings':len(patch_info['implementation']['warnings'])+len(patch_info['tests']['warnings'])})
    return results

def collect_one(dataset_file,selected_csv,run_dir,instance_id,mode='image',network_enabled=False,timeout=900,cache_root=None):
    if not network_enabled: raise PermissionError('network collection requires explicit network_enabled=true')
    selected={r['instance_id'] for r in load_csv(selected_csv)}
    if instance_id not in selected: raise ValueError('instance_id is not in the fixed selected task list')
    row=next(r for r in read_rows(dataset_file) if r['instance_id']==instance_id)
    case=safe_case_dir(run_dir,instance_id); case.mkdir(parents=True,exist_ok=True)
    phase='image_inspect'
    try:
      if mode=='image':
        inspect=subprocess.run(['docker','image','inspect',row['image']],capture_output=True,text=True,timeout=30)
        pull_record=None
        if inspect.returncode:
            phase='image_pull'; pull=subprocess.run(['docker','pull',row['image']],capture_output=True,text=True,timeout=timeout)
            pull_record={'attempted':True,'returncode':pull.returncode,'output':(pull.stdout+'\n'+pull.stderr)[-2000:]}
            if pull.returncode:
                result={'source_status':'unavailable','base_verification_status':'not_checked','environment_status':'image_pull_failed','image_ref':row['image'],'pull':pull_record}
            else:
                phase='container_probe'; result=probe_docker(row['image'],row['repo'],row['base_commit'],run_dir,timeout,instance_id=instance_id)
        else:
            phase='container_probe'; result=probe_docker(row['image'],row['repo'],row['base_commit'],run_dir,timeout,instance_id=instance_id)
        if pull_record: result['pull']=pull_record
      elif mode=='git': phase='git_fetch'; result=collect_git(row['repo'],row['base_commit'],cache_root,timeout)
      elif mode=='auto': raise ValueError('auto mode requires explicit orchestration; select image or git for this run')
      else: raise ValueError(f'unsupported collection mode: {mode}')
    except subprocess.TimeoutExpired as exc:
        result={'source_status':'unavailable','base_verification_status':'not_checked','environment_status':'download_timeout' if phase in ('image_pull','git_fetch') else 'probe_timeout','failure_stage':phase,'error_type':'TimeoutExpired','error':f'{phase} exceeded {timeout}s','timeout_seconds':timeout,'command':exc.cmd}
    except Exception as exc:
        result={'source_status':'unavailable','base_verification_status':'not_checked','environment_status':'collection_failed','failure_stage':phase,'error_type':type(exc).__name__,'error':' '.join(str(exc).split())[:1000]}
    env=case/'environment.json'; env.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    if result.get('source_status')=='available' and result.get('base_verification_status')=='matched' and '_inventory_records' in result:
        inventory=result.pop('_inventory_records'); tree=result.pop('_directory_tree')
        (case/'file_inventory.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in inventory))
        (case/'directory_tree.txt').write_text(tree)
        result['file_count']=len(inventory)
        env.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    manifest_path=case/'collection_manifest.json'
    manifest=json.loads(manifest_path.read_text()) if manifest_path.exists() else {'instance_id':instance_id,'artifacts':{}}
    required_files=('task_record.json','problem_statement.md','hints_text.md','gold.patch','test.patch','eval_script.sh','patch_files.json','environment.json','file_inventory.jsonl','directory_tree.txt')
    materials_ok=all((case/name).is_file() for name in required_files)
    manifest['collection_status']='complete' if result.get('source_status')=='available' and result.get('base_verification_status')=='matched' and result.get('inventory_status')=='complete' and materials_ok else 'partial'
    manifest['status']='materials_extracted' if manifest['collection_status']!='complete' else 'online_collection_complete'
    manifest['collection_stage']='online_complete' if manifest['collection_status']=='complete' else 'online_failed_or_partial'
    manifest['failure_stage']=None if manifest['collection_status']=='complete' else result.get('failure_stage','image_or_git_collection')
    manifest['error_type']=result.get('error_type'); manifest['error']=result.get('error')
    manifest['artifacts']={}
    for p in case.iterdir():
        if p.is_file() and p.name!='collection_manifest.json': manifest['artifacts'][p.name]={'size_bytes':p.stat().st_size,'sha256':sha256_file(p)}
    manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    result['collection_status']='complete' if result.get('source_status')=='available' and result.get('base_verification_status')=='matched' and result.get('inventory_status')=='complete' else 'partial'
    return result

def aggregate_run(run_dir):
    root=Path(run_dir); rows=[]
    for p in sorted((root/'cases').glob('*/collection_manifest.json')) if (root/'cases').exists() else []:
        m=json.loads(p.read_text()); envp=p.parent/'environment.json'; env=json.loads(envp.read_text()) if envp.exists() else {}
        default_state='partial' if envp.exists() and env.get('failure_stage') else 'not_attempted'
        rows.append({'instance_id':m['instance_id'],'status':m.get('status'),'collection_status':m.get('collection_status',default_state),'failure_stage':m.get('failure_stage') or env.get('failure_stage'),'error_type':m.get('error_type') or env.get('error_type'),'error':m.get('error') or env.get('error'),'source_status':env.get('source_status','not_attempted'),'base_verification_status':env.get('base_verification_status','not_attempted'),'environment_status':env.get('environment_status','not_attempted'),'repository_path':env.get('repository_path',''),'warnings':len(m.get('patch_warnings',{}).get('implementation',{}).get('warnings',[]))+len(m.get('patch_warnings',{}).get('tests',{}).get('warnings',[]))})
    out=root/'aggregate'; out.mkdir(exist_ok=True)
    with (out/'collection_results.csv').open('w',newline='',encoding='utf-8') as f:
        fields=['instance_id','status','collection_status','failure_stage','error_type','error','source_status','base_verification_status','environment_status','repository_path','warnings']; w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(rows)
    (out/'collection_report.md').write_text('# Collection report\n\n'+f'Tasks: {len(rows)}\n\n'+'\n'.join(f"- {x['instance_id']}: {x['collection_status']} / {x['failure_stage'] or '-'} / {x['source_status']} / {x['base_verification_status']} / {x['environment_status']}" for x in rows)+'\n')
    rm=root/'run_manifest.json'
    if rm.exists():
        manifest=json.loads(rm.read_text()); manifest['collected_cases']=len(rows)
        manifest['status']='complete' if rows and all(x['collection_status']=='complete' for x in rows) else 'partial'
        rm.write_text(json.dumps(manifest,indent=2)+'\n')
    return rows

def valid_run_dir(project_dir,run_dir):
    project=Path(project_dir).resolve(); runs=(project/'runs').resolve(); candidate=Path(run_dir).resolve()
    if candidate==runs or runs not in candidate.parents: raise ValueError('run-dir must be a child of configured project runs/')
    manifest=candidate/'run_manifest.json'; selection=project/'inputs/selection_manifest.json'; selected=project/'inputs/selected_tasks.csv'
    if not manifest.is_file(): raise ValueError(f'not a valid run: missing {manifest.name}')
    data=json.loads(manifest.read_text())
    if data.get('run_id')!=candidate.name or not data.get('selection_manifest_sha256'): raise ValueError('invalid run metadata')
    if not selection.is_file() or not selected.is_file(): raise ValueError('fixed task selection inputs are missing')
    actual=sha256_file(selection)
    if data['selection_manifest_sha256']!=actual: raise ValueError('run selection manifest hash differs from current fixed selection')
    selection_data=json.loads(selection.read_text())
    if not selected.is_file() or sha256_file(selected)!=selection_data.get('selected_tasks_sha256'): raise ValueError('selected task list does not match selection manifest')
    if data.get('config_sha256') is None: raise ValueError('run metadata lacks config provenance')
    return candidate,data

def resolve_run_dir(project_dir,run_dir=None):
    if run_dir is not None: return valid_run_dir(project_dir,run_dir)[0]
    project=Path(project_dir); valid=[]
    for child in (project/'runs').iterdir() if (project/'runs').exists() else []:
        if not child.is_dir(): continue
        try: valid.append(valid_run_dir(project,child)[0])
        except (ValueError,OSError,json.JSONDecodeError): continue
    if not valid: raise ValueError('no valid run directories found; extract a run or specify --run-dir')
    if len(valid)>1: raise ValueError('multiple valid run directories exist; specify --run-dir: '+', '.join(str(x) for x in sorted(valid)))
    return valid[0]

def _case_payload_valid(case_dir,expected_row):
    case=Path(case_dir); mpath=case/'collection_manifest.json'; envp=case/'environment.json'
    if not mpath.exists() or not envp.exists(): return False,'missing collection manifest or environment record'
    m=json.loads(mpath.read_text()); env=json.loads(envp.read_text())
    record_path=case/'task_record.json'
    record=json.loads(record_path.read_text()) if record_path.exists() else None
    identity=record or expected_row
    if identity.get('instance_id')!=expected_row['instance_id'] or identity.get('base_commit')!=expected_row['base_commit'] or identity.get('image')!=expected_row['image']:
        return False,'task_record identity/Base/image mismatch'
    if env.get('image_ref')!=expected_row['image'] or env.get('head')!=expected_row['base_commit'] or env.get('base_verification_status')!='matched':
        return False,'environment image/Base verification mismatch'
    if m.get('collection_status')!='complete' or not (case/'file_inventory.jsonl').is_file() or not (case/'directory_tree.txt').is_file():
        return False,'collection incomplete: inventory or directory tree missing'
    for name,entry in m.get('artifacts',{}).items():
        p=case/name
        if not p.is_file() or p.stat().st_size!=entry.get('size_bytes') or sha256_file(p)!=entry.get('sha256'):
            return False,f'artifact checksum mismatch: {name}'
    if m.get('instance_id')!=expected_row['instance_id']: return False,'collection manifest instance_id mismatch'
    if m.get('artifacts',{}).get('file_inventory.jsonl') is None or m.get('artifacts',{}).get('directory_tree.txt') is None: return False,'manifest missing inventory/tree artifact records'
    if m['artifacts']['file_inventory.jsonl'].get('size_bytes',0)<=0 or m['artifacts']['directory_tree.txt'].get('size_bytes',0)<=0: return False,'inventory or directory tree artifact is empty'
    formal=Path(expected_row['_formal_case'])
    if not (formal/'patch_files.json').is_file(): return False,'formal patch_files.json missing'
    if record is not None:
        for name in ('task_record.json','problem_statement.md','hints_text.md','gold.patch','test.patch','eval_script.sh'):
            p=case/name
            if p.read_bytes()!=(Path(expected_row['_formal_case'])/name).read_bytes(): return False,f'original task material differs: {name}'
    else:
        for name in ('task_record.json','problem_statement.md','hints_text.md','gold.patch','test.patch','eval_script.sh'):
            p=formal/name; entry=json.loads((formal/'collection_manifest.json').read_text()).get('artifacts',{}).get(name)
            if not p.is_file() or not entry or sha256_file(p)!=entry.get('sha256'): return False,f'formal task material provenance invalid: {name}'
    return True,''

def recover_case(source_case,destination_case,expected_row,backup_root,operations_log):
    source=Path(source_case); dest=Path(destination_case); ok,reason=_case_payload_valid(source,expected_row)
    if not ok: return {'instance_id':expected_row['instance_id'],'status':'rejected','reason':reason}
    source_manifest=json.loads((source/'collection_manifest.json').read_text())
    names=('environment.json','file_inventory.jsonl','directory_tree.txt')
    backup=Path(backup_root)/expected_row['instance_id']; backup.mkdir(parents=True,exist_ok=True)
    transferred=[]
    for name in names:
        src=source/name; dst=dest/name
        if not src.exists(): return {'instance_id':expected_row['instance_id'],'status':'rejected','reason':f'missing {name}'}
        if dst.exists():
            if dst.read_bytes()!=src.read_bytes(): return {'instance_id':expected_row['instance_id'],'status':'conflict','reason':f'destination conflict for {name}; destination unchanged'}
            continue
    manifest_path=dest/'collection_manifest.json'
    old_manifest=json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    if manifest_path.exists():
        b=backup/'collection_manifest.json'; b.write_bytes(manifest_path.read_bytes())
        (backup/'collection_manifest.sha256').write_text(sha256_file(b)+'\n')
    for name in names:
        src=source/name; dst=dest/name
        if not dst.exists():
            dst.parent.mkdir(parents=True,exist_ok=True); dst.write_bytes(src.read_bytes())
            transferred.append({'path':name,'source':str(src.resolve()),'sha256':sha256_file(dst),'size_bytes':dst.stat().st_size})
    env=json.loads((dest/'environment.json').read_text())
    new_manifest={**old_manifest,'instance_id':expected_row['instance_id'],'collection_status':'complete','status':'online_collection_complete','collection_stage':'online_complete','failure_stage':None,'recovery':{'source_directory':str(source.resolve()),'source_manifest_sha256':sha256_file(source/'collection_manifest.json'),'source_artifact_manifest':source_manifest,'recovered_at':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'files':transferred,'previous_manifest_backup':str((backup/'collection_manifest.json').resolve()) if manifest_path.exists() else None,'previous_manifest_backup_sha256':sha256_file(backup/'collection_manifest.json') if manifest_path.exists() else None}}
    new_manifest['artifacts']=dict(old_manifest.get('artifacts',{}))
    for x in transferred: new_manifest['artifacts'][x['path']]={'size_bytes':x['size_bytes'],'sha256':x['sha256']}
    # Preserve foreign directory paths using run-relative references, not old absolute paths.
    new_manifest['recovery']['source_run_relative']=str(Path('batch_logs_20261130T034019')/'cases'/expected_row['instance_id'])
    manifest_path.write_text(json.dumps(new_manifest,ensure_ascii=False,indent=2)+'\n')
    log={'instance_id':expected_row['instance_id'],'status':'recovered_complete','source':str(source.resolve()),'destination':str(dest.resolve()),'files':transferred,'manifest_backup':new_manifest['recovery']['previous_manifest_backup']}
    operations_log.append(log)
    return log

def run_batch(project_dir,run_dir,selected_csv,dataset_file,executor,skip_ids=(),log_dir=None):
    run,_=valid_run_dir(project_dir,run_dir); rows=load_csv(selected_csv); dataset={x['instance_id']:x for x in read_rows(dataset_file)}
    skipped=set(skip_ids); logs=Path(log_dir or (Path(project_dir)/'logs')); logs.mkdir(parents=True,exist_ok=True)
    batch_id=time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())+'-'+hashlib.sha256(os.urandom(8)).hexdigest()[:8]
    results=[]; child=None
    try:
        for item in rows:
            iid=item['instance_id']; case=run/'cases'/iid
            if iid in skipped:
                results.append({'instance_id':iid,'status':'skipped_by_request'}); continue
            record=json.loads((case/'task_record.json').read_text()) if (case/'task_record.json').exists() else {}
            current=dataset.get(iid,{})
            if record and (record.get('base_commit')!=current.get('base_commit') or record.get('image')!=current.get('image')):
                results.append({'instance_id':iid,'status':'failed_validation','error':'task record identity/Base/image does not match dataset'}); continue
            envp=case/'environment.json'; mp=case/'collection_manifest.json'
            if mp.exists() and envp.exists():
                m=json.loads(mp.read_text()); env=json.loads(envp.read_text())
                valid,reason=_case_payload_valid(case,{'instance_id':iid,'base_commit':record.get('base_commit'),'image':record.get('image'),'_formal_case':str(case)}) if record else (False,'missing task record')
                if valid and m.get('collection_status')=='complete':
                    results.append({'instance_id':iid,'status':'skipped_completed'}); continue
            log=logs/f'{batch_id}-{iid}.log'
            try:
                result=executor(iid,log)
                state=result.get('collection_status','partial')
                results.append({'instance_id':iid,'status':'complete' if state=='complete' else 'partial','log':str(log)})
            except KeyboardInterrupt:
                raise
            except Exception as exc:
                log.write_text(f'{type(exc).__name__}: {exc}\n')
                case=run/'cases'/iid; case.mkdir(parents=True,exist_ok=True)
                env={'source_status':'unavailable','base_verification_status':'not_checked','environment_status':'collection_failed','failure_stage':'online_collection','error_type':type(exc).__name__,'error':' '.join(str(exc).split())[:1000]}
                (case/'environment.json').write_text(json.dumps(env,ensure_ascii=False,indent=2)+'\n')
                manifest_path=case/'collection_manifest.json'
                m=json.loads(manifest_path.read_text()) if manifest_path.exists() else {'instance_id':iid,'artifacts':{}}
                m.update({'collection_status':'partial','status':'materials_extracted','collection_stage':'online_failed_or_partial','failure_stage':'online_collection','error_type':type(exc).__name__,'error':env['error']})
                m['artifacts']={p.name:{'size_bytes':p.stat().st_size,'sha256':sha256_file(p)} for p in case.iterdir() if p.is_file() and p.name!='collection_manifest.json'}
                manifest_path.write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n')
                results.append({'instance_id':iid,'status':'failed','failure_stage':'online_collection','error_type':type(exc).__name__,'error':' '.join(str(exc).split())[:1000],'log':str(log)})
    except KeyboardInterrupt:
        if child is not None and child.poll() is None:
            child.terminate()
            try: child.wait(timeout=10)
            except Exception: child.kill(); child.wait()
        results.append({'status':'batch_interrupted'})
    summary={'batch_id':batch_id,'run_dir':str(run),'results':results,'started_at':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'interrupted':any(x.get('status')=='batch_interrupted' for x in results)}
    out=logs/f'{batch_id}-results.json'; out.write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    aggregate_run(run)
    return summary
