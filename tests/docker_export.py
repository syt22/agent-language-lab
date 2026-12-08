"""Optional unrelated source export fixture on one pinned image; no tests/model."""
import sys,tempfile,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from workspace_runner import load_task,create,export_patch,call,dx,git
from lab_paths import runs_root
with tempfile.TemporaryDirectory(prefix='lab-docker-',dir=runs_root()) as td:
    run=Path(td);t,image=load_task('jqlang__jq-2919');ids=[]
    try:
        c=create(t,image,run,'fixture');ids.append(c)
        dx(c,'bash','-c',"printf '\nUnrelated export fixture.\n' >> /testbed/README.md")
        patch=export_patch(c,t,image,run)
        r=create(t,image,run,'replay');ids.append(r)
        call(['docker','cp',str(patch),r+':/tmp/replay.patch']);git(r,t,'apply','/tmp/replay.patch')
        assert b'Unrelated export fixture.' in dx(r,'cat','/testbed/README.md').stdout
        print('PASS actual pinned Docker export/replay; no issue changes/test execution')
    finally:
        for c in ids:call(['docker','rm','-f',c],check=False)
