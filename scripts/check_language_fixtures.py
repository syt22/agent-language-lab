#!/usr/bin/env python3
"""Offline language-condition acceptance; no Docker or model network calls."""
import hashlib,json,sys,tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import run_agent as runner
from summarize_language_runs import collect,write_summary

def main():
    tasks=json.loads((runner.ROOT/'config/tasks.json').read_text())['tasks']
    for t in tasks:
        rendered=[]
        for lang in t['candidate_languages']:
            prompt,identity=runner.language_condition(t,' '+lang.upper()+' ')
            assert identity['requested_implementation_language']==lang
            assert identity['experiment_mode']=='specified_language' and identity['language_compliance_status']=='not_reviewed'
            rendered.append(prompt.replace(runner.LANGUAGE_TEMPLATE.format(language=lang),'<same language condition>').replace(runner.LANGUAGE_PREFIX.format(language=lang),'<same prefix>').replace(runner.LANGUAGE_SELF_CHECK.format(language=lang),'<same self-check>'))
            # Material is rendered from the issue, never gold/test/analysis files.
            from jinja2 import Template
            text=Template(prompt).render(task=Path(t['sources']['problem_statement']['path']).read_text(),repository_path='/testbed',task_environment=runner.TASK_ENVIRONMENTS[t['instance_id']],command_timeout_seconds=300)
            for key in ('gold_patch','test_patch'):
                assert Path(t['sources'][key]['path']).read_text() not in text
            assert t['sources']['analysis']['path'] not in text
        assert rendered[0]==rendered[1]
        ordinary,identity=runner.language_condition(t)
        assert ordinary==runner.INSTANCE and identity['prompt_version']==runner.PROMPT_VERSION and identity['requested_implementation_language'] is None
        material={'version':runner.PROMPT_VERSION,'system':runner.SYSTEM,'instance':runner.INSTANCE,'task_environments':runner.TASK_ENVIRONMENTS}
        assert identity['prompt_sha256']==hashlib.sha256(json.dumps(material,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    # Gson gets the same verified toolchain facts in both language conditions.
    gson=next(t for t in tasks if t['instance_id']=='google__gson-2024')
    from jinja2 import Template
    paired=[]
    for lang in ('Java','Kotlin'):
        template,identity=runner.language_condition(gson,lang)
        rendered=Template(template).render(task='fixture issue',repository_path='/testbed',task_environment=runner.TASK_ENVIRONMENTS[gson['instance_id']],command_timeout_seconds=300)
        for fact in ('/opt/kotlin-1.6.21/bin/kotlinc','kotlin-maven-plugin:1.6.21','/root/.m2/repository','source/target is 1.6','release 9','No network','mvn -o -pl gson'):
            assert fact in rendered
        assert identity['prompt_version']==runner.LANGUAGE_PROMPT_VERSION
        paired.append(rendered.replace(runner.LANGUAGE_TEMPLATE.format(language=lang),'LANGUAGE_SLOT').replace(runner.LANGUAGE_PREFIX.format(language=lang),'PREFIX_SLOT').replace(runner.LANGUAGE_SELF_CHECK.format(language=lang),'CHECK_SLOT'))
    assert paired[0]==paired[1]
    with tempfile.TemporaryDirectory() as td:
        root=Path(td);saved_argv=sys.argv
        try:
            for task in tasks:
                sys.argv=['run_agent.py','--run-dir',str(root/'invalid'),'--instance-id',task['instance_id'],'--implementation-language','INVALID_LANGUAGE']
                with patch.object(runner,'create') as create,patch.object(runner,'read_api_key') as key,patch.object(runner,'run_path') as rp:
                    try:runner.main()
                    except ValueError:pass
                    else:raise AssertionError('invalid language accepted')
                    create.assert_not_called();key.assert_not_called();rp.assert_not_called()
            # Use the real framework loop and run/result persistence; replace
            # only container interactions and evaluation with local fixtures.
            for i,lang in enumerate(('go','c',None)):
                run=root/f'run{i}';run.mkdir()
                argv=['run_agent.py','--run-dir',str(run),'--instance-id','caddyserver__caddy-6051','--agent-config',str(runner.ROOT/'config/agent.mock.yaml'),'--mock']
                if lang:argv+=['--implementation-language',lang]
                sys.argv=argv
                def export(*args):
                    p=run/'candidate.patch';p.write_text('');return p
                def execute(action,**kwargs):
                    if action['command'].strip()=='echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT':
                        from minisweagent.exceptions import Submitted
                        raise Submitted({'role':'exit','content':'','extra':{'exit_status':'Submitted','submission':''}})
                    return {'output':'fixture','returncode':0,'exception_info':''}
                with patch.object(runner,'run_path',return_value=run),patch.object(runner,'create',return_value='fixture'),patch.object(runner.ContainerEnvironment,'execute',side_effect=execute),patch.object(runner,'export_patch',side_effect=export),patch.object(runner,'evaluate',return_value={'status':'test_failed','tests':{'FAIL_TO_PASS':{'target':'failed'},'PASS_TO_PASS':{'regression':'passed'}}}),patch.object(runner,'call'),patch.object(runner.subprocess,'run',return_value=SimpleNamespace(returncode=1)):
                    runner.main()
                case=run/'caddyserver__caddy-6051'
                result=json.loads((case/'agent_result.json').read_text());assert result['status']=='completed' and result['request_count']==4
                cfg=json.loads((case/'run_config.json').read_text())
                for k in ('experiment_mode','requested_implementation_language','language_condition_template_version','language_condition_template_sha256','prompt_version','prompt_sha256','language_compliance_status'):assert result[k]==cfg[k]
                trajectory=json.loads((case/'trajectory.json').read_text())
                initial=trajectory['messages'][1]['content']
                if lang:assert runner.LANGUAGE_TEMPLATE.format(language='Go' if lang=='go' else 'C') in initial
                else:assert 'For this run, implement' not in initial
            # Exercise unknown usage and historical schema without rewriting real runs.
            p=root/'run2/caddyserver__caddy-6051/agent_result.json';r=json.loads(p.read_text());r['usage']={'input_tokens':None,'output_tokens':None,'total_tokens':None};r['status']='agent_error'
            for k in ('experiment_mode','requested_implementation_language','language_condition_template_version','language_condition_template_sha256'):r.pop(k,None)
            p.write_text(json.dumps(r))
            rows=collect([root/f'run{i}' for i in range(3)])
            assert [r['requested_implementation_language'] for r in rows]==['Go','C',None]
            assert rows[2]['total_tokens'] is None and rows[2]['agent_status']=='agent_error'
            assert rows[0]['evaluation_status']=='test_failed'
            assert all(r['language_compliance_status']=='not_reviewed' for r in rows)
            write_summary(rows,root/'summary.csv',root/'summary.md')
            assert ',,' in (root/'summary.csv').read_text()
            assert len(collect([root/'run0',root/'run1']))==2
            assert all(r['same_task_config_consistent']=='yes' for r in collect([root/'run0',root/'run1']))
        finally:sys.argv=saved_argv
    print('language condition and summary offline fixtures passed')
if __name__=='__main__':main()
