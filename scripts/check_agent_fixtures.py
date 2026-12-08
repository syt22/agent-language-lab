#!/usr/bin/env python3
"""Small local checks for budget-stop and request-error persistence/cleanup."""
import json,tempfile
from pathlib import Path
from types import SimpleNamespace
from minisweagent.agents.default import DefaultAgent
from minisweagent.exceptions import LimitsExceeded
from agent_environment import ContainerEnvironment
from agent_models import MockTextModel
from agent_environment import ContainerEnvironment
from workspace_runner import call
from workspace_runner import cleanup_evaluation_container,persist_evaluation_result

def check_usage_adapter():
    """Exercise the production UsageTextModel with only its HTTP call mocked."""
    import os
    os.environ['LITELLM_LOCAL_MODEL_COST_MAP']='True'
    import litellm
    from agent_models import UsageTextModel
    old_completion=litellm.completion
    def response(usage=None,content='```mswea_bash_command\necho ok\n```'):
        return SimpleNamespace(
            usage=usage,
            model='fixture-model',
            choices=[SimpleNamespace(message=SimpleNamespace(content=content),finish_reason='stop')],
            model_dump=lambda **kwargs:{'model':'fixture-model','usage':usage or {}},
        )
    try:
        # The production constructor must preserve flattened LiteLLM options
        # inside mini-SWE-agent's only supported model_kwargs field.
        routed=UsageTextModel(api_key='fixture-secret',model_name='openai/qwen3.7-plus',api_base='https://fixture.invalid/v1',max_tokens=8192,timeout=300,litellm_retries=0,cost_tracking='ignore_errors')
        assert routed.config.model_kwargs=={'api_base':'https://fixture.invalid/v1','max_tokens':8192,'timeout':300,'num_retries':0,'max_retries':0}
        model=UsageTextModel(api_key='fixture-secret',max_total_tokens=10,model_name='fixture/model',cost_tracking='ignore_errors')
        assert model.token_budget_exceeded is False and model.serialize()['info']['config']['model']['token_usage_known'] is False
        litellm.completion=lambda **kwargs:response({'prompt_tokens':3,'completion_tokens':2,'total_tokens':5})
        msg=model.query([]);assert msg['extra']['token_budget_exceeded'] is False
        assert model.serialize()['info']['config']['model']['usage_records'][0]['total_tokens']==5

        fail=UsageTextModel(api_key='fixture-secret',max_retries=0,model_name='fixture/model',cost_tracking='ignore_errors')
        litellm.completion=lambda **kwargs:(_ for _ in ()).throw(RuntimeError('offline fixture'))
        try:fail.query([])
        except RuntimeError:pass
        else:raise AssertionError('request error was not propagated')
        serialized=fail.serialize()['info']['config']['model']
        assert serialized['token_budget_exceeded'] is False and serialized['usage_records'][0]['total_tokens'] is None

        missing=UsageTextModel(api_key='fixture-secret',model_name='fixture/model',cost_tracking='ignore_errors')
        litellm.completion=lambda **kwargs:response(None)
        missing.query([]);assert missing.serialize()['info']['config']['model']['token_usage_known'] is False

        malformed=UsageTextModel(api_key='fixture-secret',model_name='fixture/model',cost_tracking='ignore_errors')
        raw_bad='```bash\necho wrong-tag\n```'
        litellm.completion=lambda **kwargs:response({'prompt_tokens':4,'completion_tokens':3,'total_tokens':7},raw_bad)
        try:malformed.query([])
        except Exception as exc:
            from minisweagent.exceptions import FormatError
            assert isinstance(exc,FormatError)
        else:raise AssertionError('malformed action output was accepted')
        malformed_record=malformed.serialize()['info']['config']['model']['usage_records'][0]
        assert malformed_record['format_error'] is True and malformed_record['format_error_output']==raw_bad

        limited=UsageTextModel(api_key='fixture-secret',max_total_tokens=4,model_name='fixture/model',cost_tracking='ignore_errors')
        litellm.completion=lambda **kwargs:response({'prompt_tokens':3,'completion_tokens':2,'total_tokens':5})
        limited_msg=limited.query([]);assert limited.token_budget_exceeded and limited_msg['extra']['actions']==[]

        # A failed constructor must remain safe to record and clean up: the
        # runner's exception/finally branch does not rely on the delegate.
        from unittest.mock import patch
        with patch('minisweagent.models.litellm_textbased_model.LitellmTextbasedModel',side_effect=RuntimeError('construct failed')):
            try:UsageTextModel(api_key='fixture-secret',model_name='fixture/model')
            except RuntimeError:pass
        assert model.serialize()['info']['config']['model']['token_budget_exceeded'] is False
        # Exercise run_agent's real constructor-failure path without Docker or
        # credentials: result persistence and cleanup must still happen.
        import sys
        import run_agent
        from unittest.mock import Mock
        root=Path(run_agent.ROOT);run_dir=root/'runs'/'fixture-constructor-error'
        if run_dir.exists():
            import shutil;shutil.rmtree(run_dir)
        cfg=Path(tempfile.gettempdir())/'pilot-agent-constructor-fixture.yaml'
        cfg.write_text('provider: fixture\nbase_url: http://invalid\napi_mode: chat_completions\nmodel: fixture\napi_key_file: /not/read\nlimits: {}\nagent: {}\n')
        saved_argv=sys.argv
        rm_calls=[]
        def no_network(*args,**kwargs):raise AssertionError('model network path reached')
        def empty_patch(*args):
            p=run_dir/'caddyserver__caddy-6051'/'export'/'candidate.patch';p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'');return p
        try:
            sys.argv=['run_agent.py','--run-dir',str(run_dir),'--instance-id','caddyserver__caddy-6051','--agent-config',str(cfg),'--real','--allow-real-model']
            with patch.object(run_agent,'read_api_key',return_value='fixture-secret'), patch.object(run_agent,'create',return_value='fixture-container'), patch.object(run_agent,'UsageTextModel',side_effect=RuntimeError('delegate construction failed')), patch.object(run_agent,'export_patch',side_effect=empty_patch), patch.object(run_agent,'evaluate',return_value=None), patch.object(run_agent,'call',side_effect=lambda args,**kw:(rm_calls.append(args) or SimpleNamespace(returncode=0,stdout=b'',stderr=b''))), patch.object(run_agent.subprocess,'run',return_value=SimpleNamespace(returncode=1)):
                try:run_agent.main()
                except SystemExit:pass
            result=json.loads((run_dir/'caddyserver__caddy-6051'/'agent_result.json').read_text())
            assert result['status']=='agent_error' and 'delegate construction failed' in result['error']
            assert result['workspace_container_removed'] is True and result['real_model_requests']==0
            assert any(args[:3]==['docker','rm','-f'] for args in rm_calls)
        finally:
            sys.argv=saved_argv;cfg.unlink(missing_ok=True)
            import shutil;shutil.rmtree(run_dir,ignore_errors=True)
    finally:
        litellm.completion=old_completion

def check_unlimited_and_deadline():
    """Real framework loop and production model, synthetic API usage only."""
    from unittest.mock import patch
    from types import SimpleNamespace
    import yaml,litellm
    from agent_models import UsageTextModel
    from agent_deadline import AgentDeadline
    from minisweagent.exceptions import Submitted,TimeExceeded
    class Env:
        def __init__(self):self.executed=[]
        def get_template_vars(self):return {}
        def serialize(self):return {}
        def execute(self,action):
            self.executed.append(action['command'])
            if action['command']=='submit':raise Submitted({'role':'exit','content':'','extra':{'exit_status':'Submitted'}})
            return {'output':'ok','returncode':0,'exception_info':''}
    with tempfile.TemporaryDirectory() as td:
        for limit,want in [(0,'Submitted'),(40,'LimitsExceeded')]:
            env=Env();model=MockTextModel(['true']*41+['submit'],[{'prompt_tokens':1,'completion_tokens':1,'total_tokens':2}]*42)
            agent=DefaultAgent(model,env,system_template='sys',instance_template='task',step_limit=limit,cost_limit=0,output_path=Path(td)/'loop.json')
            assert agent.run()['exit_status']==want
            assert len(env.executed)==(42 if limit==0 else 40)
        now=[0.0]
        def response():
            return __import__('litellm').ModelResponse(model='fixture',usage={'prompt_tokens':2,'completion_tokens':1,'total_tokens':3},choices=[{'finish_reason':'stop','message':{'role':'assistant','content':'```mswea_bash_command\necho safe\n```'}}])
        def model():
            m=UsageTextModel(api_key='fixture',model_name='openai/fixture',timeout=300,max_total_tokens=2,cost_tracking='ignore_errors')
            m._delegate._calculate_cost=lambda r:{'cost':0.0};return m
        with patch('agent_deadline.time.monotonic',side_effect=lambda:now[0]):
            m=model();m.deadline=AgentDeadline(10);env=Env()
            with patch.object(litellm,'completion',return_value=response()):
                agent=DefaultAgent(m,env,system_template='s',instance_template='t',step_limit=0,cost_limit=0,output_path=Path(td)/'tokens.json')
                assert agent.run()['exit_status']=='TokenBudgetExceeded'
            assert not env.executed and m.request_records[0]['total_tokens']==3
            assert m.request_records[0]['action_suppressed_by_token_budget']
            m=model();m.deadline=AgentDeadline(10)
            def late(**kwargs):
                assert kwargs['timeout']==10
                now[0]=11;return response()
            with patch.object(litellm,'completion',side_effect=late):
                agent=DefaultAgent(m,env,system_template='s',instance_template='t',step_limit=0,cost_limit=0,output_path=Path(td)/'late.json')
                assert agent.run()['exit_status']=='TimeExceeded'
            assert m.request_records[0]['total_tokens']==3 and m.request_records[0]['action_suppressed_by_time_budget']
            now[0]=0;m=model();m.deadline=AgentDeadline(0.5)
            class ConnectionError(Exception):pass
            with patch.object(litellm,'completion',side_effect=ConnectionError('fixture')),patch('agent_deadline.time.sleep',side_effect=lambda n:now.__setitem__(0,now[0]+n)) as sleep:
                try:m.query([])
                except TimeExceeded:pass
                else:raise AssertionError('retry passed deadline')
                assert sleep.call_args.args[0]==0.5 and len(m.request_records)==1
                assert m.request_records[0]['total_tokens'] is None
            now[0]=0;deadline=AgentDeadline(0.25)
            env=ContainerEnvironment(container_id='fixture');env.deadline=deadline
            class Proc:
                returncode=0
                def communicate(self,timeout=None):
                    assert timeout<=0.25
                    return b'ok',b''
            with patch('agent_environment.subprocess.Popen',return_value=Proc()) as pop:
                result=env.execute({'command':'true'})
                assert result['effective_command_timeout_seconds']==0.25
                now[0]=1
                try:env.execute({'command':'must not start'})
                except TimeExceeded:pass
                else:raise AssertionError('expired command ran')
                assert pop.call_count==1
    src=yaml.safe_load(Path('config/agent.qwen.yaml').read_text());new=yaml.safe_load(Path('config/agent.qwen.unlimited-500k.yaml').read_text())
    expected=__import__('copy').deepcopy(src);expected['limits'].update(max_steps=0,max_total_tokens=500000)
    assert new==expected and new['limits']['total_runtime_seconds']==3600
    print('unlimited/deadline fixtures passed; all mock usage is synthetic')

def main():
    check_usage_adapter()
    check_unlimited_and_deadline()
    # A completed test log must be persisted before container removal; removal
    # timeout is an orthogonal cleanup error and cannot erase the test result.
    import subprocess
    with tempfile.TemporaryDirectory() as td:
        out=Path(td);out.mkdir(exist_ok=True)
        record={'FAIL_TO_PASS':['target_test'],'PASS_TO_PASS':['regression_test']}
        log='test target_test ... FAILED\ntest regression_test ... ok\ntest result: FAILED. 1 passed; 1 failed; 0 ignored\n'
        saved=persist_evaluation_result(out,{},log,record,1,None,None,0)
        from unittest.mock import patch
        with patch('workspace_runner.call',side_effect=subprocess.TimeoutExpired(['docker','rm','-f','fixture'],30)):
            saved=cleanup_evaluation_container('fixture',saved,timeout=30)
        on_disk=json.loads((out/'result.json').read_text())
        assert on_disk['tests']=={'FAIL_TO_PASS':{'target_test':'failed'},'PASS_TO_PASS':{'regression_test':'passed'}}
        assert saved['status']=='test_failed' and 'timed out' in saved['cleanup_error']
        # No observed test output remains incomplete and is not called passed.
        empty=persist_evaluation_result(out,{},'',record,None,'execution interrupted',None,0)
        assert empty['tests']['FAIL_TO_PASS']['target_test']=='not_run'
        assert empty['status']!='passed'
    # Submission is recognized only through the dedicated command and exact
    # successful output. Similar text from arbitrary shell output stays normal.
    from unittest.mock import patch
    from agent_environment import SUBMIT_COMMAND,ContainerEnvironment
    class FakeProc:
        def __init__(self,rc,out):self.returncode=rc;self.out=out
        def communicate(self,timeout=None):return self.out,b''
    env=ContainerEnvironment(container_id='fixture',repository_path='/testbed')
    for command,out,should_submit in [
        (SUBMIT_COMMAND,b'COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT\n',True),
        ('echo Task completed',b'Task completed\n',False),
        ('cat result.txt',b'prefix COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT\n',False),
        ('printf x; echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT',b'xCOMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT\n',False),
    ]:
        with patch('agent_environment.subprocess.Popen',return_value=FakeProc(0,out)):
            try:env.execute({'command':command});submitted=False
            except Exception as exc:
                from minisweagent.exceptions import Submitted
                if not isinstance(exc,Submitted):raise
                submitted=True
        assert submitted is should_submit,(command,submitted)
    submit_model=MockTextModel([SUBMIT_COMMAND],[{'prompt_tokens':1,'completion_tokens':1,'total_tokens':2}])
    submit_agent=DefaultAgent(submit_model,env,system_template='sys',instance_template='task',step_limit=5,cost_limit=0,wall_time_limit_seconds=10)
    with patch('agent_environment.subprocess.Popen',return_value=FakeProc(0,b'COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT\n')):
        outcome=submit_agent.run()
    assert outcome['exit_status']=='Submitted' and submit_model.calls==1
    # Render the exact initial templates as the real run does: protocol,
    # environment caveats and timeout must reach the first user request.
    from run_agent import SYSTEM,INSTANCE,TASK_ENVIRONMENTS,PROMPT_VERSION
    rendered=INSTANCE.replace('{{ task }}','fixture issue').replace('{{ repository_path }}','/testbed').replace('{{ task_environment }}',TASK_ENVIRONMENTS['google__gson-2024']).replace('{{ command_timeout_seconds }}','60')
    assert 'mswea_bash_command' in SYSTEM and 'one separate final action' in SYSTEM
    assert 'do not invoke Gradle' in rendered and 'No network' in rendered and '60 seconds' in rendered
    assert PROMPT_VERSION=='0.6.0-legacy-canonical-v1'
    with tempfile.TemporaryDirectory() as td:
        p=Path(td)/'trajectory.json';env=ContainerEnvironment(container_id='invalid',repository_path='/testbed')
        model=MockTextModel(['echo should-not-run'],[{'prompt_tokens':2,'completion_tokens':1,'total_tokens':3}])
        agent=DefaultAgent(model,env,system_template='sys',instance_template='task',step_limit=1,cost_limit=0,wall_time_limit_seconds=10,output_path=p)
        agent.run();d=json.loads(p.read_text());assert d['messages'][-1]['extra']['exit_status']=='LimitsExceeded'
        # Request-error path: a model exception must leave a serializable trace.
        q=Path(td)/'error.json'
        class Failing:
            config=type('Cfg',(),{'model_name':'fixture'})()
            def format_message(self,**x):return x
            def get_template_vars(self,**x):return {}
            def serialize(self):return {'info':{'config':{'model':{'model_name':'fixture'}}}}
            def query(self,*a,**k):raise RuntimeError('fixture provider error')
        bad=DefaultAgent(Failing(),env,system_template='sys',instance_template='task',step_limit=1,cost_limit=0,output_path=q)
        try:bad.run()
        except RuntimeError:pass
        assert q.exists() and json.loads(q.read_text())['messages'][-1]['extra']['exit_status']=='RuntimeError'
    import sys
    if '--offline' in sys.argv:
        print('offline protocol, budget and adapter fixtures passed');return
    # Real per-command timeout and container cleanup exercise the adapter's
    # exception path without starting an Agent or model request.
    cid=subprocess.run(['docker','create','--label','implementation-pilot.step4.fixture=timeout','--network','none','--entrypoint','/bin/bash','implementation-pilot/caddy:step2-20261201','-c','sleep 60'],capture_output=True,text=True,check=True).stdout.strip()
    try:
        call(['docker','start',cid]);env=ContainerEnvironment(container_id=cid,repository_path='/testbed',command_timeout_seconds=1)
        output=env.execute({'command':'sleep 10'})
        assert output['returncode']!=0
    finally:call(['docker','rm','-f',cid],check=False)
    assert subprocess.run(['docker','inspect',cid],capture_output=True).returncode!=0
    print('budget-stop and request-error trajectory fixtures passed')
if __name__=='__main__':main()
