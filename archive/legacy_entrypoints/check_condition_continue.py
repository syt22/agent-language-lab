#!/usr/bin/env python3
import contextlib,io,json,tempfile
from pathlib import Path
from condition_continue_scheduler import classify,inventory,schedule

def main():
 with tempfile.TemporaryDirectory() as td:
  root=Path(td);conditions=[{'condition_id':str(i),'instance_id':'task','implementation_language':str(i)} for i in range(6)]
  good={'instance_id':'task','status':'Submitted','error':None,'workspace_container_removed':True,'evaluation':{'status':'test_failed','container_removed':True,'cleanup_error':None}}
  export={**good,'status':'TokenBudgetExceeded','error':'export_error: ValueError: binary change requires explicit handling; export rejected','candidate_patch_path':None,'evaluation':None}
  x=classify(export);assert x['category']=='export_failed' and x['evaluation_status']=='not_started' and x['cleanup']['evaluation']=='not_started' and not x['systemic_stop']
  def save(c,d):
   p=root/c['condition_id']/'task';p.mkdir(parents=True);(p/'agent_result.json').write_text(json.dumps(d))
  save(conditions[0],export);old=(root/'0/task/agent_result.json').read_bytes();(root/'0.driver.log').write_text('untouched')
  (root/'5').mkdir();assert inventory(root,conditions)[2][0]['condition_id']=='5';(root/'5').rmdir()
  clock=[0];active=[];starts=[];peak=[0]
  class Child:
   def __init__(self,c):self.c=c;self.pid=200+int(c['condition_id']);self.end=clock[0]+(1 if c['condition_id']=='2' else 3);self.done=False
   def poll(self):
    if clock[0]<self.end:return None
    if not self.done:
     d=good.copy()
     if self.c['condition_id']=='2':d['error']='AuthenticationError: invalid API key'
     save(self.c,d);self.done=True;active.remove(self)
    return 0
   def wait(self):clock[0]=max(clock[0],self.end);return self.poll()
  def popen(cmd,**kw):
   key=Path(cmd[cmd.index('--run-dir')+1]).name;c=next(c for c in conditions if c['condition_id']==key);starts.append(key);p=Child(c);active.append(p);peak[0]=max(peak[0],len(active));return p
  logs=root/'logs';logs.mkdir()
  with contextlib.redirect_stdout(io.StringIO()):ok=schedule(root,conditions,logs,popen,lambda _:clock.__setitem__(0,clock[0]+1))
  assert not ok and starts==['1','2'] and peak[0]==2 and not active and (root/'1/task/agent_result.json').exists() and not (root/'3').exists()
  assert old==(root/'0/task/agent_result.json').read_bytes() and (root/'0.driver.log').read_text()=='untouched'
  # A fresh run containing a completed export error continues to later conditions.
  root2=root/'continue';root2.mkdir();root=root2;active.clear();starts.clear();peak[0]=0;clock[0]=0
  cs=[conditions[0],conditions[3],conditions[4]];conditions=cs;save(cs[0],export);logs=root/'logs';logs.mkdir()
  with contextlib.redirect_stdout(io.StringIO()):ok=schedule(root,cs,logs,popen,lambda _:clock.__setitem__(0,clock[0]+1))
  assert ok and starts==['3','4'] and peak[0]<=2
  fail={**good,'status':'agent_error','error':'ConnectionError','valid_model_messages':0,'usage_records':[{'error_type':'APIConnectionError','error':'Connection error'}]}
  assert classify(fail)['api_failure_kind']=='network_or_service';assert not classify({**fail,'valid_model_messages':1})['api_failure_kind']
 print('condition policy fixtures passed: export continues, no evaluation cleanup inference, no retry, systemic drain, <=2, no overwrite; no API/Docker')
if __name__=='__main__':main()
