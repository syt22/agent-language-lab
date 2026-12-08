import sys,tempfile,subprocess,json,os
from pathlib import Path
from unittest.mock import patch
R=Path(__file__).resolve().parents[1];sys.path.insert(0,str(R/'scripts'))
import workspace_runner as w
out=Path(__import__('os').environ.get('LAB_FIXTURE_OUTPUT','validation/local'))
results=[]
for scenario in ['positive','tracked','staged','symlink','binary','missing_source','root_config','admin_script','upstream_config','unknown_ignored']:
 with tempfile.TemporaryDirectory() as td:
  repo=Path(td)/'repo';repo.mkdir();run=Path(td)/'run';source=w.DOCUSAURUS_SOURCE_MAP[next(iter(w.DOCUSAURUS_SOURCE_MAP))];output=next(iter(w.DOCUSAURUS_SOURCE_MAP))
  def git(*args):return subprocess.run(['git','-C',str(repo),*args],capture_output=True,check=True)
  git('init','-q');git('config','user.email','fixture@example.invalid');git('config','user.name','fixture')
  for p,body in [(source,'export const a=1;\n'),('.gitignore','packages/docusaurus-theme-classic/lib/\n'),('package.json','{}\n'),('admin/scripts/copyUntypedFiles.js','// fixed\n'),('tsconfig.json','{}\n')]:
   q=repo/p;q.parent.mkdir(parents=True,exist_ok=True);q.write_text(body)
  if scenario=='tracked':
   q=repo/output;q.parent.mkdir(parents=True,exist_ok=True);q.write_text('export const old=0;\n');git('add','-f',output)
  git('add','.');git('commit','-qm','base');base=git('rev-parse','HEAD').stdout.decode().strip();tree=git('write-tree').stdout.decode().strip()
  (repo/source).write_text('export const a=2;\n');q=repo/output;q.parent.mkdir(parents=True,exist_ok=True);q.write_text('export const a=2;\n')
  if scenario=='staged':git('add','-f',output)
  if scenario=='symlink':q.unlink();q.symlink_to(repo/source)
  if scenario=='binary':q.write_bytes(b'\x00binary')
  if scenario=='missing_source':(repo/source).unlink()
  if scenario=='root_config':(repo/'package.json').write_text('{"changed":true}\n')
  if scenario=='admin_script':(repo/'admin/scripts/copyUntypedFiles.js').write_text('// changed\n')
  if scenario=='upstream_config':(repo/'tsconfig.json').write_text('{"changed":true}\n')
  if scenario=='unknown_ignored':(q.parent/'handwritten.js').write_text('const mustNotDrop=1;\n')
  t={'instance_id':'facebook__docusaurus-9183','base_commit':base,'container_repository_path':str(repo)}
  def local_git(cid,t,*args,check=True):return subprocess.run(['git','-C',str(repo),*args],capture_output=True,check=check)
  def dx(cid,*args,check=True,**kw):
   if args==('cat','/tmp/implementation-pilot-ignored-sources'):return subprocess.CompletedProcess(args,0,b'{}',b'')
   if args[0]=='node':
    try:
     for path in args[3:]:
      q=Path(path);assert q.is_file() and not q.is_symlink() and q.stat().st_size<=10000000
      data=q.read_bytes();assert b'\0' not in data;data.decode('utf-8')
     return subprocess.CompletedProcess(args,0,b'',b'')
    except Exception:return subprocess.CompletedProcess(args,1,b'',(str(args)+': '+repr(__import__('sys').exc_info()[1])).encode())
   return subprocess.run(args,capture_output=True,check=check)
  error=None
  with patch.object(w,'owned'),patch.object(w,'git',side_effect=local_git),patch.object(w,'dx',side_effect=dx),patch.object(w,'workspace_tree',return_value=tree):
   try:p=w.export_patch('local',t,'fixture-image',run)
   except Exception as e:error=str(e)
  expected=scenario in ('positive','tracked','staged')
  assert (error is None)==expected,(scenario,error)
  if expected:
   data=p.read_bytes();assert source.encode() in data
   if scenario=='positive':assert output.encode() not in data
   else:assert output.encode() in data
   # Real pristine Git worktree replay, not mock export logic.
   replay=Path(td)/'replay';subprocess.run(['git','clone','-q',str(repo),str(replay)],check=True)
   subprocess.run(['git','-C',str(replay),'apply',str(p)],check=True)
   assert (replay/source).read_bytes()==(repo/source).read_bytes()
  export=run/t['instance_id']/'export';dest=out/'export_evidence'/scenario;dest.mkdir(parents=True,exist_ok=True)
  for f in export.iterdir(): (dest/f.name).write_bytes(f.read_bytes())
  results.append({'scenario':scenario,'expected_export':expected,'error':error,'passed':True})
(out/'export_checks.json').write_text(json.dumps(results,indent=2)+'\n');print(json.dumps(results,indent=2))
