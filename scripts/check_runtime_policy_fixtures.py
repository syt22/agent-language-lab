"""Resource policy checks using production adapter and framework, no network/Docker."""
import json,tempfile,hashlib,os
from pathlib import Path
from unittest.mock import patch
import yaml
os.environ['LITELLM_LOCAL_MODEL_COST_MAP']='True'
from agent_runtime_policy import apply_policy,Observer
from agent_models import UsageTextModel
from agent_deadline import AgentDeadline
from minisweagent.agents.default import DefaultAgent
from minisweagent.exceptions import Submitted
from litellm import ModelResponse
import litellm
class Env:
 def __init__(self):self.executed=[]
 def get_template_vars(self):return {}
 def serialize(self):return {}
 def execute(self,a):
  self.executed.append(a['command'])
  if a['command']=='submit':raise Submitted({'role':'exit','content':'','extra':{'exit_status':'Submitted'}})
  return {'output':'ok','returncode':0,'exception_info':''}
def response(command):return ModelResponse(model='fixture',usage={'prompt_tokens':600000,'completion_tokens':10,'total_tokens':600010},choices=[{'finish_reason':'stop','message':{'role':'assistant','content':f'```mswea_bash_command\n{command}\n```'}}])
with tempfile.TemporaryDirectory() as td:
 root=Path(td)
 for cfg in ['config/agent.qwen.legacy-canonical-500k-v1.yaml','config/agent.qwen.legacy-canonical-self-analysis-c-v1.yaml']:
  raw=Path(cfg).read_bytes();c=yaml.safe_load(raw);effective,identity=apply_policy(c,cfg,'config/runtime-policy.jq-ac-unlimited-v1.yaml')
  assert c['limits']['max_total_tokens']==500000 and effective['limits']['max_total_tokens'] is None
  assert raw==Path(cfg).read_bytes() and identity['token_limit_enabled'] is False
  for k in c:
   if k!='limits':assert c[k]==effective[k]
 for limit,want in [(500000,'TokenBudgetExceeded'),(None,'Submitted')]:
  m=UsageTextModel(api_key='fixture',model_name='openai/fixture',max_total_tokens=limit,timeout=300,cost_tracking='ignore_errors',response_dir=root/str(limit)/'responses',request_dir=root/str(limit)/'requests');m._delegate._calculate_cost=lambda r:{'cost':0.0};m.deadline=AgentDeadline(3600);env=Env()
  with patch.object(litellm,'completion',side_effect=[response('true'),response('submit')]):
   agent=DefaultAgent(m,env,system_template='s',instance_template='t',step_limit=0,cost_limit=0,output_path=root/str(limit)/'trajectory.json');assert agent.run()['exit_status']==want
  assert (env.executed==['true','submit']) if limit is None else not env.executed
  assert m.request_records[0]['total_tokens']==600010
 o=Observer(root/'observer.jsonl',{'version':'identical-action-observer-v1','threshold':10})
 for i in range(10):o.observe(i,i,'same',{'output':'same','returncode':0})
 rows=[json.loads(x) for x in o.path.read_text().splitlines()];assert rows[-1]['suspected_stagnation'] and not rows[-1]['stopped'] and rows[-1]['state_fingerprint'] is None
 o.observe(11,11,'same',{'output':'changed','returncode':0});assert len(o.sequence)==1
 o.observe(12,12,'different',{'output':'changed','returncode':0});assert len(o.sequence)==1
 print('PASS policy allowlist, original config bytes, >500k production loop, normal submission, record-only threshold/reset, finite JSON')
from check_agent_fixtures import check_unlimited_and_deadline,check_usage_adapter
check_unlimited_and_deadline();check_usage_adapter()
print('PASS retained deadline, late response suppression, command deadline, retry, format, API error/save/cleanup fixtures')
