#!/usr/bin/env python3
"""Temporary files and mock child processes only; no API/Docker/task tests."""
import tempfile,json,io,contextlib
from pathlib import Path
from resume_twenty_parallel import inventory,schedule

def main():
    with tempfile.TemporaryDirectory() as td:
        root=Path(td);conditions=[{'condition_id':str(i),'instance_id':'task','implementation_language':'C'} for i in range(6)]
        good={'instance_id':'task','status':'TokenBudgetExceeded','error':None,'workspace_container_removed':True,'evaluation':{'status':'test_failed','container_removed':True,'cleanup_error':None}}
        def result(c,value):
            p=root/c['condition_id']/'task';p.mkdir(parents=True);(p/'agent_result.json').write_text(json.dumps(value))
        result(conditions[0],good);old=root/'0/task/agent_result.json';oldbytes=old.read_bytes();(root/'0.driver.log').write_text('old log')
        (root/'1').mkdir();assert inventory(root,conditions)[2][0]['condition_id']=='1';(root/'1').rmdir()
        active=[];peak=0;starts=[];clock=[0]
        class Child:
            def __init__(self,c):self.c=c;self.pid=100+int(c['condition_id']);self.ready=clock[0]+(1 if c['condition_id']=='1' else 3);self.done=False
            def poll(self):
                if clock[0]<self.ready:return None
                if not self.done:
                    d=dict(good)
                    if self.c['condition_id']=='1':d['error']='fixture API failure'
                    result(self.c,d);active.remove(self);self.done=True
                return 0
            def wait(self):clock[0]=max(clock[0],self.ready);return self.poll()
        def popen(cmd,**kw):
            nonlocal peak
            key=Path(cmd[cmd.index('--run-dir')+1]).name;c=next(c for c in conditions if c['condition_id']==key);assert key!='0';starts.append(key);p=Child(c);active.append(p);peak=max(peak,len(active));return p
        logs=root/'handoff';logs.mkdir()
        with contextlib.redirect_stdout(io.StringIO()):ok=schedule(root,conditions,logs,popen,lambda _:clock.__setitem__(0,clock[0]+1))
        assert not ok and peak==2 and starts==['1','2'] and not active
        assert (root/'2/task/agent_result.json').exists() and not (root/'3').exists()
        assert old.read_bytes()==oldbytes and (root/'0.driver.log').read_text()=='old log'
        assert len(inventory(root,conditions)[2])==1
        # Successful children keep filling slots, no condition gets a second attempt.
        root2=root/'success';root2.mkdir();root_save=root;root=root2;logs=root/'logs';logs.mkdir();starts.clear();peak=0
        original_result=result
        # no failure condition among these IDs
        cs=[{'condition_id':str(i),'instance_id':'task','implementation_language':'C'} for i in range(3,6)];conditions=cs
        with contextlib.redirect_stdout(io.StringIO()):ok=schedule(root,cs,logs,popen,lambda _:clock.__setitem__(0,clock[0]+1))
        assert ok and peak<=2 and len(starts)==len(set(starts))==3
    print('parallel continuation fixtures passed: <=2, skip completed, incomplete reject, stop launches/drain peers, no overwrite; no API/Docker')
if __name__=='__main__':main()
