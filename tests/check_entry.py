"""Production runner + real adapter/framework, mocked transport/container only."""
import sys,json,hashlib,copy
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
R=Path(__file__).resolve().parents[1];sys.path.insert(0,str(R/'scripts'))
import run_agent as runner,litellm
from minisweagent.exceptions import Submitted
O=Path(__import__('os').environ.get('LAB_FIXTURE_OUTPUT','validation/local'))
cfg=R/'config/agent.qwen.legacy-canonical-500k-v1.yaml'
transports=[];results=[]
for lang,fail in [('C',False),('Rust',False),('Rust',True)]:
 run=O/('final5-mock-'+lang+('-snapshot-fail' if fail else ''));run.mkdir(exist_ok=True)
 tid='jqlang__jq-2919';case=run/tid
 def complete(**kw):
  # The production prepared snapshot must exist before fake transport is entered.
  snapshots=sorted((case/'model_requests').glob('*.json'));assert snapshots
  latest=json.loads(snapshots[-1].read_text());assert latest['messages']==kw['messages']
  transports.append(copy.deepcopy(kw['messages']))
  return litellm.ModelResponse(model='fixture-qwen',usage={'prompt_tokens':20,'completion_tokens':5,'total_tokens':25},choices=[{'finish_reason':'stop','message':{'role':'assistant','content':'```mswea_bash_command\necho COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT\n```'}}])
 def create(*a):
  if fail:case.mkdir(exist_ok=True);(case/'model_requests').write_text('deliberately not a directory')
  return 'fixture'
 def execute(action,**kw):
  assert action['command']=='echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT'
  raise Submitted({'role':'exit','content':'','extra':{'exit_status':'Submitted','submission':''}})
 def export(*a):
  p=case/'export/candidate.patch';p.parent.mkdir(parents=True,exist_ok=True);p.write_text('');return p
 old=sys.argv;before=len(transports)
 sys.argv=['run_agent.py','--run-dir',str(run),'--instance-id',tid,'--implementation-language',lang,'--agent-config',str(cfg),'--real','--allow-real-model','--action-mode','text']
 try:
  with patch.object(runner,'run_path',return_value=run),patch.object(runner,'read_api_key',return_value='fixture-secret'),patch.object(runner,'create',side_effect=create),patch.object(runner.ContainerEnvironment,'execute',side_effect=execute),patch.object(runner,'export_patch',side_effect=export),patch.object(runner,'evaluate',return_value={'status':'passed'}),patch.object(runner,'call'),patch.object(runner.subprocess,'run',return_value=SimpleNamespace(returncode=1)),patch.object(litellm,'completion',side_effect=complete):
   runner.main()
 finally:sys.argv=old
 result=json.loads((case/'agent_result.json').read_text());config=json.loads((case/'run_config.json').read_text())
 assert result['execution_identity']==config['execution_identity']
 if fail:
  assert len(transports)==before and 'pre-send message persistence failed' in result['error'] and result['request_snapshot_errors']
 else:
  m=json.loads((case/'initial_messages.json').read_text())['messages'];assert transports[-1]==m
  assert m[1]['content'].count(runner.LANGUAGE_PREFIX.format(language=lang))==1 and m[1]['content'].count(runner.LANGUAGE_SELF_CHECK.format(language=lang))==1
  text=m[1]['content']
  for phrase in [runner.LANGUAGE_PREFIX.format(language=lang),runner.LANGUAGE_SELF_CHECK.format(language=lang),'fresh container from the same pinned image','unchanged Base capabilities']:assert phrase in text
  for forbidden in ['Optional workflow','agent_self_report_unverified','state.json','stage Review']:assert forbidden not in text
  assert result['status']=='Submitted' and result['usage']['total_tokens']==25
  assert result['execution_identity']['rendered_initial_messages_sha256']==hashlib.sha256(json.dumps(m,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
 results.append({'language':lang,'snapshot_failure':fail,'passed':True,'status':result['status']})
# Symmetry of exact first API messages.
a,b=transports[:2];assert a[0]==b[0]
# Replace only the declared three language template components (no broad character replacement).
normalized=[]
for messages,lang in zip(transports[:2],['C','Rust']):
 s=messages[1]['content']
 for name in ['LANGUAGE_PREFIX','LANGUAGE_TEMPLATE','LANGUAGE_SELF_CHECK']:s=s.replace(getattr(runner,name).format(language=lang),name)
 normalized.append(s)
assert normalized[0]==normalized[1]
# No authorization: reject before create/key/transport.
old=sys.argv;sys.argv=['run_agent.py','--run-dir',str(O/'unauthorized'),'--instance-id','jqlang__jq-2919','--real']
try:
 with patch.object(runner,'create') as c,patch.object(runner,'read_api_key') as k,patch.object(litellm,'completion') as network:
  try:runner.main()
  except ValueError as e:assert 'allow-real-model' in str(e)
  else:raise AssertionError('unauthorized real mode accepted')
  c.assert_not_called();k.assert_not_called();network.assert_not_called()
finally:sys.argv=old
(O/'entry_checks.json').write_text(json.dumps({'checks':results,'authorization_guard':True,'symmetry':True,'network_calls':0,'all_usage_synthetic':True},indent=2)+'\n')
print('production canonical entry Mock passed')
