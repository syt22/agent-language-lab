"""Offline production adapter/framework workflow checks. All usage is synthetic."""
import copy
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
os.environ['LITELLM_LOCAL_MODEL_COST_MAP'] = 'True'
import litellm
from litellm import ModelResponse
from agent_models import UsageTextModel
from agent_workflow import WorkRecord, DesignStateAgent, workflow_prompt, DESIGN_FIELDS, STATE_FIELDS, REVIEW_FIELDS, MARKER, CONTROL_PATH
from agent_environment import SUBMIT_COMMAND
from minisweagent.exceptions import Submitted
from agent_deadline import AgentDeadline


def record(stage='Design'):
    return {'language':'Rust','stage':stage,'design':{k:'unrelated fixture '+k for k in DESIGN_FIELDS},
            'state':{k:'none' for k in STATE_FIELDS},'review':{k:'unverified fixture '+k for k in REVIEW_FIELDS} if stage=='Review' else None}


class Env:
    def __init__(self):self.raw=None;self.executed=[]
    def read(self,limit):
        if self.raw is None:raise FileNotFoundError('control file missing')
        return self.raw
    def execute(self,action):
        command=action['command'];self.executed.append(command)
        if command.startswith('record '):self.raw=command[7:]
        if command==SUBMIT_COMMAND:raise Submitted({'role':'exit','content':'','extra':{'exit_status':'Submitted'}})
        return {'output':'fixture output','returncode':0,'exception_info':''}
    def get_template_vars(self):return {}
    def serialize(self):return {}


def run_case(root,name,actions,budget=500000,late=False,error=False):
    out=root/name;out.mkdir()
    env=Env();work=WorkRecord('Rust',out/'records',env.read,fixed={'network':'none','total_tokens':budget})
    model=UsageTextModel(api_key='SYNTHETIC_FIXTURE_KEY',model_name='openai/fixture',api_base='https://fixture.invalid/v1',max_tokens=8192,timeout=300,max_retries=0,max_total_tokens=budget,response_dir=out/'responses',request_dir=out/'requests',cost_tracking='ignore_errors')
    model._delegate._calculate_cost=lambda r:{'cost':0.0}
    agent=DesignStateAgent(model,env,work_record=work,system_template='one shell action',instance_template='ORIGINAL ISSUE: unrelated fixture\n'+workflow_prompt('Rust'),step_limit=30,cost_limit=0,output_path=out/'trajectory.json')
    stream=iter(actions);now=[0.0]
    def transport(**kw):
        assert kw['model']=='openai/fixture' and kw['max_tokens']==8192 and kw['num_retries']==kw['max_retries']==0
        assert kw['api_base']=='https://fixture.invalid/v1'
        assert sum(MARKER in m.get('content','') for m in kw['messages'])==1
        assert 'ORIGINAL ISSUE' in kw['messages'][1]['content']
        assert 'reasoning_content' not in json.dumps(kw['messages'])
        if error:raise RuntimeError('synthetic transport failure')
        command=next(stream)
        if late:now[0]=11
        content='malformed' if command=='BAD_FORMAT' else '```mswea_bash_command\n'+command+'\n```'
        return ModelResponse(model='fixture',choices=[{'finish_reason':'stop','message':{'role':'assistant','content':content,'reasoning_content':'not injected'}}],usage={'prompt_tokens':10,'completion_tokens':5,'total_tokens':15})
    with patch('agent_deadline.time.monotonic',side_effect=lambda:now[0]):
        model.deadline=AgentDeadline(10 if late else 3600)
        with patch.object(litellm,'completion',side_effect=transport):
            try:result=agent.run()
            except RuntimeError as exc:
                assert error and 'transport failure' in str(exc)
                result={'exit_status':'RuntimeError'}
    saved=json.loads((out/'trajectory.json').read_text())
    assert saved['explicit_design_state']['events']
    assert all(MARKER not in m.get('content','') for m in saved['messages'])
    assert saved['explicit_design_state']['language_compliance_status']=='not_reviewed'
    for p in (out/'requests').glob('*.json'):
        import hashlib
        assert hashlib.sha256(p.read_bytes()).hexdigest()==p.with_suffix('.sha256').read_text().strip()
    (out/'result.json').write_text(json.dumps({'synthetic':True,'exit_status':result['exit_status'],'usage':model.request_records},indent=2))
    return result,env,work,agent


def main():
    import sys
    root=Path(sys.argv[1]);root.mkdir(exist_ok=False)
    design=record();implement=record('Implement');rev=copy.deepcopy(implement);rev['design']['interfaces']='revised unrelated interface';rev['state']['design_revision_reason']='new fixture discovery';review=copy.deepcopy(rev);review['stage']='Review';review['review']=record('Review')['review']
    action=lambda r:'record '+json.dumps(r)
    result,env,work,agent=run_case(root,'normal',['browse',SUBMIT_COMMAND,action(design),action(implement),'unrelated edit',action(rev),action(review),SUBMIT_COMMAND])
    assert result['exit_status']=='Submitted' and env.executed.count(SUBMIT_COMMAND)==1
    assert work.current['design']['interfaces']=='revised unrelated interface'
    assert agent.n_calls==8
    # Generate a readable exact pre-send snapshot sample, not reconstructed history.
    sample=root/'normal'/'requests'/'0008.json'
    (root/'message_example.md').write_text('# Synthetic final request (transport-boundary snapshot)\n\n```json\n'+json.dumps(json.loads(sample.read_text()),indent=2)+'\n```\n')
    badlang=record();badlang['language']='C'
    missing=record();del missing['design']['base_reuse']
    overlong=record();overlong['state']['next_step']='x'*9000
    immutable=record();immutable['fixed_language']='C'
    result,env,work,agent=run_case(root,'invalid',[action(record('Implement')),action(badlang),'record {',action(missing),action(overlong),action(immutable),action(design),action(implement),action(record('Review')),SUBMIT_COMMAND])
    errors=[e.get('error','') or '' for e in work.events]
    assert all(any(word in err for err in errors) for word in ('before entering','immutable','JSONDecodeError','base_reuse','exceeds','exactly'))
    assert result['exit_status']=='Submitted'
    for name,actions,kwargs,want in [('tokens',['browse'],{'budget':1},'TokenBudgetExceeded'),('time',['browse'],{'late':True},'TimeExceeded'),('format',['BAD_FORMAT','BAD_FORMAT','BAD_FORMAT'],{},'RepeatedFormatError'),('error',['browse'],{'error':True},'RuntimeError')]:
        result,env,work,agent=run_case(root,name,actions,**kwargs)
        assert result['exit_status']==want,(name,result)
        if name in ('tokens','time','error'):assert not env.executed
    # Invalid live file cannot reuse previously accepted Review; revision invalidates Review.
    env=Env();w=WorkRecord('Rust',root/'direct',env.read)
    for r in (design,implement,record('Review')):env.raw=json.dumps(r);w.refresh(1)
    env.raw='{';w.refresh(2);assert not w.valid
    env.raw=json.dumps(rev);w.refresh(3);assert w.valid and w.current['stage']=='Implement'
    wrong=copy.deepcopy(rev);wrong['language']='C';env.raw=json.dumps(wrong);w.refresh(4);assert not w.valid
    no_reason=copy.deepcopy(rev);no_reason['design']['interfaces']='another';no_reason['state']['design_revision_reason']='none';env.raw=json.dumps(no_reason);w.refresh(5);assert not w.valid
    # Evidence write failure is explicit and cannot yield submission approval.
    from unittest.mock import patch as mockpatch
    env.raw=json.dumps(design)
    with mockpatch.object(Path,'open',side_effect=OSError('fixture disk error')):
        try:w.refresh(6)
        except RuntimeError as exc:assert 'persistence failed' in str(exc)
        else:raise AssertionError('silent persistence failure')
    assert not w.valid and 'persistence failed' in w.serialize()['events'][-1]['error']
    # Actual local Git path boundary, no task code/test execution.
    import subprocess
    repo=root/'git-repository';repo.mkdir()
    control=root/'outside-control';control.mkdir();(control/'state.json').write_text(json.dumps(design))
    (repo/'unrelated.rs').write_text('// unrelated source fixture\n')
    subprocess.run(['git','init','-q',str(repo)],check=True)
    subprocess.run(['git','-C',str(repo),'add','-A'],check=True)
    paths=subprocess.run(['git','-C',str(repo),'ls-files'],check=True,capture_output=True,text=True).stdout.splitlines()
    assert paths==['unrelated.rs'] and not CONTROL_PATH.startswith('/testbed/')
    (root/'summary.json').write_text(json.dumps({'passed':True,'real_model_calls':0,'all_usage':'synthetic','cases':['normal','invalid','tokens','time','format','error','revision','persistence failure','outside repository Git boundary']},indent=2))
    print('explicit design/state offline fixtures passed; synthetic usage only')
if __name__=='__main__':main()
