import subprocess
from pathlib import Path,PurePosixPath

def validate_relpath(repo_root,rel):
    p=PurePosixPath(rel)
    if p.is_absolute() or '..' in p.parts or not p.parts: raise ValueError('invalid repository relative path')
    root=Path(repo_root).resolve(); out=root.joinpath(*p.parts); resolved=out.resolve(strict=False)
    if root not in resolved.parents and resolved!=root: raise ValueError('path escapes repository root')
    cur=root
    for part in p.parts:
        cur=cur/part
        if cur.is_symlink(): raise ValueError('symlink access forbidden')
    return out

class ReadOnlyRepoTools:
    def __init__(self,container,repo_path,allowed_env=()): self.container=container; self.repo=repo_path; self.allowed=set(allowed_env)
    def _path(self,rel):
        p=PurePosixPath(rel)
        if p.is_absolute() or '..' in p.parts: raise ValueError('invalid repository relative path')
        cur=PurePosixPath(self.repo)
        for part in p.parts:
            cur=cur/part
            check=subprocess.run(['docker','exec',self.container,'/bin/sh','-c','test ! -L "$1"','sh',str(cur)],capture_output=True,timeout=15)
            if check.returncode: raise ValueError('symlink path forbidden')
        resolved=subprocess.run(['docker','exec',self.container,'realpath','-m',str(PurePosixPath(self.repo)/p)],capture_output=True,text=True,timeout=15)
        out=resolved.stdout.strip(); base=str(PurePosixPath(self.repo))
        if out!=base and not out.startswith(base.rstrip('/')+'/'): raise ValueError('path escapes repository root')
        return out
    def call(self,name,args):
        if name=='list_directory':
            rel=args.get('path','.')
            target=self.repo if rel=='.' else self._path(rel)
            cmd=['find',target,'-mindepth','1','-maxdepth','1','-printf','%f\t%y\t%s\n']
        elif name=='read_file':
            rel=args.get('path',''); target=self._path(rel); start=int(args.get('start_line',1)); count=min(int(args.get('max_lines',200)),500)
            if start<1 or count<1: raise ValueError('invalid line range')
            cmd=['awk','-v',f's={start}','-v',f'e={start+count-1}','NR>=s&&NR<=e {{print NR ":" $0}}',target]
        elif name=='search_text':
            rel=args.get('path','.')
            target=self.repo if rel=='.' else self._path(rel)
            query=args.get('query','')
            if not query or len(query)>256: raise ValueError('invalid search query')
            cmd=['rg','-n','--no-heading','--fixed-strings','--max-count','50',query,target]
        elif name=='file_metadata':
            rel=args.get('path',''); target=self._path(rel); cmd=['stat','-c','%F\t%s\t%a',target]
        else: raise ValueError('unknown readonly tool')
        return subprocess.run(['docker','exec',self.container,*cmd],capture_output=True,text=True,timeout=30)
