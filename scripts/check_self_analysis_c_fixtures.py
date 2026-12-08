#!/usr/bin/env python3
"""Offline acceptance fixtures for self-analysis-c-v1; no model, Docker, or task code."""
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml
from minisweagent.agents.default import DefaultAgent
from minisweagent.exceptions import Submitted

from agent_models import MockTextModel
from agent_self_analysis import AnalysisRecorder, CONTROL_PATH, wrap_environment, install_agent_hooks
from run_agent import (SELF_ANALYSIS_PROMPT, LANGUAGE_PREFIX, LANGUAGE_SELF_CHECK,
                       SYSTEM, TASK_ENVIRONMENTS, language_condition, validate_self_analysis_config)
from workspace_runner import load_task
from jinja2 import Template
import subprocess


class Env:
    def __init__(self, directory, repo='/testbed'):
        self.config = SimpleNamespace(container_id='fixture-container', repository_path=repo, command_timeout_seconds=300)
        self.deadline = None
        self.action_index = 0
        self.raw = None
        self.status = []
        self.diff_hash = hashlib.sha256(b'').hexdigest()
        self.commands = []

    def execute(self, action, cwd='', *, timeout=None):
        self.action_index += 1
        self.commands.append(action['command'])
        if action['command'].strip() == 'echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT':
            raise Submitted({'role':'exit','content':'','extra':{'exit_status':'Submitted','submission':''}})
        return {'output':'fixture output','returncode':0,'exception_info':'','duration_seconds':0.0}

    def get_template_vars(self, **kwargs): return {}
    def serialize(self): return {'info':{'config':{'environment':{'fixture':True}}}}


def run_loop(out, actions, contents, *, expected_stop='Submitted'):
    env=Env(out)
    def fake_run(argv, **kwargs):
        cmd=argv[-1]
        if 'head -c' in cmd:
            item=contents.pop(0) if contents else 'missing'
            if item=='missing':return SimpleNamespace(returncode=44,stdout=b'',stderr=b'')
            if item=='symlink':return SimpleNamespace(returncode=44,stdout=b'',stderr=b'')
            import base64
            return SimpleNamespace(returncode=0,stdout=base64.b64encode(item.encode()),stderr=b'')
        if 'implementation-pilot-baseline-tree' in cmd:
            return SimpleNamespace(returncode=0,stdout=(" M src/main.c\n"+hashlib.sha256(b'fixture diff').hexdigest()+"  -\n").encode(),stderr=b'')
        return SimpleNamespace(returncode=1,stdout=b'',stderr=b'candidate state unavailable')
    model=MockTextModel(actions,[{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15} for _ in actions])
    recorder=AnalysisRecorder(env=env,evidence_dir=out/'versions',max_chars=12000)
    wrap_environment(env,recorder)
    agent=DefaultAgent(model,env,system_template='fixture-system',instance_template='ORIGINAL ISSUE\n'+SELF_ANALYSIS_PROMPT.format(control_path=CONTROL_PATH),step_limit=0,cost_limit=0,output_path=out/'trajectory.json')
    install_agent_hooks(agent,recorder)
    with patch('agent_self_analysis.subprocess.run',side_effect=fake_run):
        result=agent.run(task='issue fixture',repository_path='/testbed',task_environment='fixture environment',command_timeout_seconds=300)
    assert result['exit_status']==expected_stop
    saved=json.loads((out/'trajectory.json').read_text())
    assert saved['self_analysis']['enabled'] and saved['self_analysis']['self_report_unverified']
    return agent,env,recorder,saved


def main():
    root=Path(sys.argv[1]);root.mkdir(parents=True,exist_ok=False)
    task,_=load_task('jqlang__jq-2919')
    _,identity=language_condition(task,'Rust')
    _,base_identity=language_condition(task,'Rust')
    initial='''# Initial analysis\n\nAdded behavior: treat -- as an option terminator before the filter. Existing code parses argv in main.\nEvidence: src/main.c main loop (observed); actual intended state transition needs confirmation (unknown).\nRust: implement the new --/program decision. C: preserve existing parser interface and project entry. This matches the fixed rule because substantive new decision is Rust; interface/build integration may stay C.\nPlan: edit Rust parser plus necessary build/call integration, then run existing entry and target tests. Risk: option/value arguments may affect the scan.'''
    revised=initial.replace('new --/program decision','new parser decision').replace('actually inspect arguments and found','')+'\n\nRevision: source inspection found existing option handlers consume values; revised the scan design to account for those before recognizing a filter. This was a new source finding.'
    final='Final comparison: implementation follows the initial Rust responsibility. I revised argument scanning after finding option-value handling; the reason is recorded above. Build integration was added; unresolved test result is unknown pending execution.'
    contents=['missing',initial,initial,revised,final,final]
    actions=['browse','save initial analysis','implement','save reasoned revision','save final comparison','echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT']
    agent,env,rec,saved=run_loop(root/'normal',actions,contents)
    assert [e['version'] for e in rec.events]==[1,2,3,4]
    assert rec.events[0]['action_index']==1 and rec.events[1]['action_index']==2 and rec.events[2]['action_index']==4 and rec.events[3]['action_index']==5
    assert all(e['candidate_state_at_capture']['observable'] for e in rec.events)
    assert saved['messages'][1]['content'].startswith('ORIGINAL ISSUE')
    assert '[C SELF-ANALYSIS CAPTURE v1' in saved['messages'][3]['content']
    assert '[C SELF-ANALYSIS SNAPSHOT v2' in saved['messages'][5]['content']
    assert '[C SELF-ANALYSIS SNAPSHOT v3' in saved['messages'][9]['content']
    assert saved['messages'][-1]['extra']['exit_status']=='Submitted'
    assert saved['self_analysis']['latest_version']==4
    versions=sorted((root/'normal/versions').glob('analysis-*.json'))
    assert len(versions)==4 and json.loads(versions[1].read_text())['content']==initial
    # Analysis is not added on each request: only the ordinary one-time observation follows a changed file.
    agent2,env2,rec2,saved2=run_loop(root/'unchanged',['browse','browse', 'echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT'],['same analysis','same analysis','same analysis'])
    assert len(rec2.events)==1
    assert sum('[C SELF-ANALYSIS SNAPSHOT' in m.get('content','') for m in saved2['messages'])==1
    # Analysis after implementation is retained against a non-empty candidate state, not retroactively labeled pre-edit.
    late='Late plan\nAnalysis written after an edit.'
    _,_,late_rec,late_saved=run_loop(root/'late',['write source first','late analysis','echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT'],['missing',late,late])
    assert late_rec.events[1]['candidate_state_at_capture']['status_lines']==[' M src/main.c']
    assert late_rec.events[1]['action_index']==2
    # Missing/empty, incomplete, oversized, non-UTF8, unsafe symlink and read exception are explicit.
    statuses=[]
    cases=[('missing','missing'),('empty',''),('incomplete','# Behavior only'),('oversized','x'*12001),('symlink','symlink'),('bad_utf8',None),('read_error',RuntimeError('fixture read error'))]
    for name,value in cases:
        envx=Env(root)
        recx=AnalysisRecorder(env=envx,evidence_dir=root/(name+'-versions'))
        def one_read(argv,**kwargs):
            if 'head -c' in argv[-1]:
                if isinstance(value,Exception):raise value
                if value is None:return SimpleNamespace(returncode=0,stdout=b'/w==',stderr=b'')
                if value in ('missing','symlink'):return SimpleNamespace(returncode=44,stdout=b'',stderr=b'')
                import base64
                return SimpleNamespace(returncode=0,stdout=base64.b64encode(value.encode()),stderr=b'')
            return SimpleNamespace(returncode=1,stdout=b'',stderr=b'not available')
        with patch('agent_self_analysis.subprocess.run',side_effect=one_read):
            note=recx.after_action(request_index=1,action_index=1,command='true')
        statuses.append((name,recx.events[0]['capture_status'],note))
    assert [x[1] for x in statuses]==['missing_or_unsafe','incomplete','readable','oversized','missing_or_unsafe','decode_error','read_error']
    assert statuses[-1][2] and 'read_error' in statuses[-1][2]
    # A configuration remains byte-for-byte unchanged; B stays independent; C explicitly disables its gate.
    a_path=Path('config/agent.qwen.legacy-canonical-500k-v1.yaml')
    b_path=Path('config/agent.qwen.legacy-canonical-jq-gate-ab-B-v1.yaml')
    c_path=Path('config/agent.qwen.legacy-canonical-self-analysis-c-v1.yaml')
    a=yaml.safe_load(a_path.read_text());b=yaml.safe_load(b_path.read_text());c=yaml.safe_load(c_path.read_text())
    assert a['workflow']['mode']=='legacy' and 'self_analysis' not in a
    assert b['submission_language_gate']['enabled'] is True and 'self_analysis' not in b
    assert c['workflow']['mode']=='legacy' and c['submission_language_gate']['enabled'] is False
    assert c['self_analysis']=={'enabled':True,'version':'self-analysis-c-v1','max_characters':12000}
    try:
        validate_self_analysis_config(enabled=True,canonical_a=True,workflow_mode='legacy',gate_enabled=True,version='self-analysis-c-v1',max_chars=12000,language='Rust',action_mode='text')
    except ValueError as exc:assert 'submission-language gate disabled' in str(exc)
    else:raise AssertionError('C+B gate combination was not refused')
    try:
        validate_self_analysis_config(enabled=True,canonical_a=True,workflow_mode='explicit-design-state-v1',gate_enabled=False,version='self-analysis-c-v1',max_chars=12000,language='Rust',action_mode='text')
    except ValueError as exc:assert 'legacy mode' in str(exc)
    else:raise AssertionError('C+B workflow combination was not refused')
    # A prompt remains exact; C appends its new section without altering fixed language facts.
    c_instance=SELF_ANALYSIS_PROMPT.format(control_path=CONTROL_PATH)
    assert 'fixed implementation-language requirement authoritative' in c_instance
    assert 'outer fence must be longer' in SYSTEM
    # A real temporary Git repository shows the control file lives outside the
    # exported candidate diff.
    repo=root/'temporary-git';(repo/'src').mkdir(parents=True);(repo/'src/main.c').write_text('int main(void) { return 0; }\n')
    subprocess.run(['git','init','-q',str(repo)],check=True);subprocess.run(['git','-C',str(repo),'config','user.email','fixture@example.invalid'],check=True);subprocess.run(['git','-C',str(repo),'config','user.name','Fixture'],check=True)
    subprocess.run(['git','-C',str(repo),'add','src/main.c'],check=True);subprocess.run(['git','-C',str(repo),'commit','-qm','base'],check=True)
    control=root/'control-analysis.md';control.write_text(initial)
    diff=subprocess.run(['git','-C',str(repo),'diff','HEAD'],check=True,capture_output=True,text=True).stdout
    assert str(control).startswith(str(root)) and CONTROL_PATH not in diff and 'Initial analysis' not in diff
    (root/'summary.json').write_text(json.dumps({'passed':True,'real_model_calls':0,'docker_calls':0,'task_code_or_tests_run':False,'fixture':'production DefaultAgent loop with MockTextModel and mocked external reader','record_versions':len(rec.events),'observation_once_per_changed_version':True,'submit_unchanged':True,'cases':statuses},indent=2)+'\n')
    print('self-analysis-c offline fixtures passed; synthetic usage only; no model/container/task tests')


if __name__=='__main__':main()
