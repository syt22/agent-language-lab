#!/usr/bin/env python3
"""Offline exact-identity, reporter and final-entry checks; no Docker/API."""
import json,hashlib,copy,tempfile,ast,re,types
from pathlib import Path
from unittest.mock import patch
import workspace_runner as w
from run_baselines import evaluation_script,parse_tests
from preact_results import resolve_karma
from run_agent import language_condition,TASK_ENVIRONMENTS,LANGUAGE_TEMPLATE
ROOT=w.ROOT

def main():
    tasks=json.loads((ROOT/'config/tasks.json').read_text())['tasks'];conditions=json.loads((ROOT/'config/conditions.ten-task-v1.json').read_text())['conditions']
    assert len(conditions)==20 and len({(c['instance_id'],c['implementation_language']) for c in conditions})==20
    assert len({c['condition_id'] for c in conditions})==20
    r=ROOT/'runs/ten-task-readiness-20261202'
    prior=json.loads((ROOT/'runs/ten-task-preparation-20261202/baseline_acceptance.json').read_text())['new_tasks']
    byid={x['instance_id']:x for x in prior}
    for t in tasks:
        loaded,image=w.load_task(t['instance_id']);assert image.startswith('sha256:') and len(image)==71
        prompts=[]
        from jinja2 import Template
        for lang in t['candidate_languages']:
            text,identity=language_condition(t,lang.upper());rendered=Template(text).render(task='issue-only',repository_path='/testbed',task_environment=TASK_ENVIRONMENTS[t['instance_id']],command_timeout_seconds=300)
            prompts.append(rendered.replace(LANGUAGE_TEMPLATE.format(language=lang),'LANGUAGE_SLOT'))
            assert 'No network' in rendered and 'pilot' not in rendered and 'gold.patch' not in rendered
        assert prompts[0]==prompts[1]
        with patch('workspace_runner.call',side_effect=AssertionError('Docker forbidden')):
            try:language_condition(t,'INVALID')
            except ValueError:pass
            else:raise AssertionError('invalid language')
        w.validate_environment(loaded,loaded.get('_workspace_baseline') or {'status':'','full_diff_sha256':'unused','submodule_sha256':None})
        bad=copy.deepcopy(loaded.get('_workspace_baseline') or {'status':'','full_diff_sha256':'unused','submodule_sha256':None});bad['status']+=' M unauthorized\n'
        try:w.validate_environment(loaded,bad)
        except ValueError:pass
        else:raise AssertionError('unregistered difference accepted')
        if t['instance_id'] in byid:
            cmd,script=evaluation_script(t)
            for state in ('base','gold'):
                before=Path(byid[t['instance_id']]['states'][state]['result_path']).parent/'adapted_eval.sh'
                assert script.encode()==before.read_bytes(),t['instance_id']
    t=next(t for t in tasks if t['instance_id']=='preactjs__preact-4152');record=json.loads((Path(t['task_material_dir'])/'task_record.json').read_text())
    logs={state:(ROOT/'runs/ten-task-baselines-20261202d'/t['instance_id']/state/'execution.log').read_text() for state in ('base','gold')}
    gold,d=resolve_karma(logs['gold'],record);assert len(d['observations'])==77 and len(gold)==76 and all(v=='passed' for v in gold.values())
    assert len(d['extra_tests'])==1 and d['extra_tests'][0]['actual_path'].startswith('Components > setState >')
    base,bd=resolve_karma(logs['base'],record);assert sum(v=='failed' for v in base.values())==1
    # Pinned official algorithm produces these same 76 IDs (including its overwrite).
    source=(r/'official_javascript_parsers.py').read_text();f=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='parse_log_karma')
    ns={'re':re,'TestStatus':types.SimpleNamespace(PASSED=types.SimpleNamespace(value='passed'),FAILED=types.SimpleNamespace(value='failed'))}
    exec('from __future__ import annotations\n'+ast.get_source_segment(source,f),ns)
    for state,values in [('base',base),('gold',gold)]:assert ns['parse_log_karma'](logs[state],None)==values
    name=record['FAIL_TO_PASS'][0];line=next(l for l in logs['gold'].splitlines() if '✔ should render a new String()' in l)
    duplicate=logs['gold'].replace(line,line+'\n'+line)
    found,detail=resolve_karma(duplicate,record);assert found[name]=='unknown' and detail['listed_tests'][name]['match_state']=='ambiguous'
    missing=logs['gold'].replace(line,'');found,detail=resolve_karma(missing,record)
    assert found[name]=='unknown' and detail['listed_tests'][name]['match_state']=='unmatched' and detail['listed_tests'][name]['execution_state']=='unknown'
    # No special normalization leaks into other parser branches.
    for x in json.loads((ROOT/'runs/ten-task-preparation-20261202/original_baseline_reuse.json').read_text()):
        t=next(t for t in tasks if t['instance_id']==x['instance_id']);p=Path(x['source']).parent;rec=json.loads((Path(t['task_material_dir'])/'task_record.json').read_text());tests,_=parse_tests((p/'execution.log').read_text(),p/'surefire-reports',rec);assert tests==x['tests']
    with tempfile.TemporaryDirectory(dir=ROOT/'runs') as td:
        for c in conditions:assert w.run_path(Path(td)/c['condition_id']).name==c['condition_id']
    # Check actual final entry ordering and single application, no candidate reset.
    src=__import__('inspect').getsource(w.evaluate)
    assert src.index("apply(out/'candidate.patch')")<src.index("apply(case/'test.patch')") and src.count("apply(case/'test.patch')")==1
    assert 'git checkout' not in src and 'git reset' not in src and 'gold.patch' not in src
    print('ten-task offline readiness fixtures passed; no API, Docker or synthetic usage generated')
if __name__=='__main__':main()
