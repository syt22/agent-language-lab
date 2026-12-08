"""Offline boundary regression; historical commands only parsed, never executed."""
import os,json,tempfile,subprocess,base64,shutil,hashlib
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
os.environ['LITELLM_LOCAL_MODEL_COST_MAP']='True'
from agent_text_actions import parse
from minisweagent.exceptions import FormatError,Submitted
from minisweagent.agents.default import DefaultAgent
from agent_models import UsageTextModel
from litellm import ModelResponse
import litellm

def rejected(s):
 try:parse(s)
 except FormatError:return
 raise AssertionError('ambiguous action accepted')
raw = "```mswea_bash_command\ncat > /tmp/analysis.md << 'EOF'\n```c\nint unrelated_marker;\n```\nEOF\ncat /tmp/analysis.md\n```"
rejected(raw)
# Change only the original opening and last closing delimiter.
new=raw.replace('```mswea_bash_command','````mswea_bash_command',1)
pos=new.rfind('```');new=new[:pos]+'````'+new[pos+3:]
a,e=parse(new);assert 'EOF\ncat /tmp/' in a[0]['command'] and '```c' in a[0]['command']
assert new[slice(*e['command_range'])]==a[0]['command']
for s in ['```mswea_bash_command\necho ok\n```','```mswea_bash_command\nprintf "%s" "$x" | cat\ncat <<\'EOF\'\nhello\nEOF\n```']:
 assert parse(s)[0]
for s in ['```mswea_bash_command\necho x','````mswea_bash_command\necho x\n```','```mswea_bash_command\nx\n```\n```mswea_bash_command\ny\n```','```mswea_bash_command\nx\n```c\ny\n```']:
 rejected(s)
with tempfile.TemporaryDirectory(prefix='fence-fix-') as td:
 root=Path(td);target=root/'analysis.md'
 body='Unicode 中文 $HOME `literal`\n```c\nint unrelated = 7;\n```\n```mswea_bash_command\necho example_only\n```\n```text\nsecond\n```\n'
 command=f"cat > '{target}' <<'MARKER'\n{body}MARKER"
 action,_=parse('````mswea_bash_command\n'+command+'\n````')
 subprocess.run(['bash','-c',action[0]['command']],check=True)
 assert target.read_bytes()==body.encode()
 # Production capture reader with only Docker transport replaced by local bounded bytes.
 from agent_self_analysis import AnalysisRecorder
 env=SimpleNamespace(config=SimpleNamespace(command_timeout_seconds=300,repository_path=str(root)),deadline=None)
 recorder=AnalysisRecorder(env=env,evidence_dir=root/'versions',max_chars=12000)
 def reader(cmd):
  if 'head -c' in cmd:return SimpleNamespace(returncode=0,stdout=base64.b64encode(target.read_bytes()),stderr=b'')
  return SimpleNamespace(returncode=0,stdout=b'\n0123456789  -\n',stderr=b'')
 with patch.object(recorder,'_exec',side_effect=reader):
  recorder.after_action(request_index=1,action_index=1,command=command)
  assert recorder.after_action(request_index=2,action_index=2,command='unchanged') is None
  target.write_text(body+'revision 理由\n');recorder.after_action(request_index=3,action_index=3,command='revision')
 assert (root/'versions/analysis-0001.md').read_bytes()==body.encode()
 assert (root/'versions/analysis-0002.md').read_bytes()==target.read_bytes()
 class Env:
  def __init__(self):self.executed=[]
  def get_template_vars(self):return {}
  def serialize(self):return {}
  def execute(self,a):
   self.executed.append(a['command'])
   if a['command']=='submit':raise Submitted({'role':'exit','content':'','extra':{'exit_status':'Submitted'}})
   return {'output':'ok','returncode':0,'exception_info':''}
 contents=['```mswea_bash_command\nmissing close','````mswea_bash_command\necho safe\n````','```mswea_bash_command\nsubmit\n```']
 def response(**kw):return ModelResponse(model='fixture',usage={'prompt_tokens':10,'completion_tokens':5,'total_tokens':15},choices=[{'finish_reason':'stop','message':{'role':'assistant','content':contents.pop(0)}}])
 model=UsageTextModel(api_key='fixture',model_name='openai/fixture',response_dir=root/'responses',request_dir=root/'requests',cost_tracking='ignore_errors');model._delegate._calculate_cost=lambda r:{'cost':0.0};env=Env()
 with patch.object(litellm,'completion',side_effect=response):
  agent=DefaultAgent(model,env,system_template='fixture',instance_template='fixture',step_limit=0,cost_limit=0,output_path=root/'trajectory.json')
  assert agent.run()['exit_status']=='Submitted'
 assert env.executed==['echo safe','submit'] and model.request_records[0]['format_error']
 for f in (root/'responses').glob('*.action-parse.json'):
  x=json.load(open(f))
  if x['status']=='accepted':assert x['raw_content'][slice(*x['command_range'])]==x['command']
 # Persist unrelated byte check and production mock evidence before temporary cleanup.
 evidence=Path(os.environ.get('LAB_FIXTURE_OUTPUT', 'validation/local/fence-evidence'))
 evidence.mkdir(parents=True,exist_ok=True)
 for folder in ['versions','responses','requests']:
  shutil.copytree(root/folder,evidence/folder,dirs_exist_ok=True)
 shutil.copy2(root/'trajectory.json',evidence/'trajectory.json')
 (evidence/'expected-initial.md').write_bytes(body.encode())
 (evidence/'actual-revised.md').write_bytes(target.read_bytes())
 (evidence/'byte-check.json').write_text(json.dumps({'initial_bytes_equal':True,'revised_bytes_equal':True,'initial_sha256':hashlib.sha256(body.encode()).hexdigest(),'revision_sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'temporary_directory_removed_on_exit':True},indent=2))
 # If parse evidence cannot be saved, refuse the action (separate infrastructure failure).
 broken=UsageTextModel(api_key='fixture',model_name='openai/fixture',response_dir=root/'blocked-responses',cost_tracking='ignore_errors')
 broken._delegate._calculate_cost=lambda r:{'cost':0.0}
 (root/'blocked-responses').mkdir()
 (root/'blocked-responses/0001.action-parse.json').write_text('existing evidence')
 with patch.object(litellm,'completion',return_value=ModelResponse(model='fixture',usage={'prompt_tokens':1,'completion_tokens':1,'total_tokens':2},choices=[{'finish_reason':'stop','message':{'role':'assistant','content':'```mswea_bash_command\necho not-executed\n```'}}])):
  try:broken.query([])
  except RuntimeError as error:assert 'action parse persistence failed' in str(error)
  else:raise AssertionError('parse save failure continued')
 assert 'action_parse_persistence_error' in broken.request_records[-1]
 print('PASS historical ambiguity rejection / outer-only migration / body bytes Unicode dollars backticks / production recovery snapshots parse records / C version capture')
from check_agent_fixtures import check_usage_adapter,check_unlimited_and_deadline
check_usage_adapter();check_unlimited_and_deadline()
print('PASS legacy legal actions / budget / time / API errors / persistence; real API=0 Docker=0 historical execution=0')
