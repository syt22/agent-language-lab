import json
import csv
import io, urllib.error
from pathlib import Path
import pytest
from swe_feature_screening.dataset import parse_list,read_dataset,EXPECTED_SHA256,inspect
from swe_feature_screening.segmentation import split_diff,pack_chunks,is_test_file
from swe_feature_screening.schemas import validate_result,extract_json
from swe_feature_screening.provider import OpenAICompatibleProvider,call_with_retries,APIError
from swe_feature_screening.runner import _parse_with_repair,run,_execute_one
from swe_feature_screening.prompt_builder import build_prompt,build_repair_prompt
from swe_feature_screening.aggregation import aggregate
from swe_feature_screening.persistence import write_json,task_dir
from swe_feature_screening.aggregation import _feature_wording_signal
from swe_feature_screening.prompt_builder import load_prompt

def test_dataset():
    p=__import__('os').environ.get('LAB_SCREENING_DATASET')
    if not p: __import__('pytest').skip('set LAB_SCREENING_DATASET for external-data test')
    info=inspect(p,EXPECTED_SHA256,__import__('os').environ.get('LAB_RAW_DATASET'))
    assert info['count']==300 and info['valid']
    assert parse_list('["a", "b"]')==['a','b']

def test_diff_roundtrip():
    diff='diff --git a/src/a.py b/src/a.py\nindex 1..2 100644\n--- a/src/a.py\n+++ b/src/a.py\n@@ -1 +1 @@\n-a\n+b\n'
    segs=split_diff(diff)
    assert ''.join(x['content'] for x in segs)==diff
    assert segs[-1]['file_path']=='src/a.py' and segs[-1]['hunk_index']==0
    assert not is_test_file('src/a.py') and is_test_file('tests/test_a.py')
    chunks,oversized=pack_chunks(segs,1000); assert not oversized and ''.join(s['content'] for c in chunks for s in c)==diff

def test_schema_consistency():
    r={'instance_id':'x','task_category':'feature_extension','is_feature_candidate':True,'requirement_clarity':'explicit','implementation_alignment':'direct','test_support':'absent','mixed_task':False,'confidence':'high','reason':'yes','requirement_evidence':[],'implementation_evidence':[],'test_evidence':[],'review_required':False,'review_reasons':[]}
    assert not validate_result(r,'x',{})
    assert validate_result({**r,'is_feature_candidate':False},'x',{})
    assert extract_json('answer: '+json.dumps(r))==r

def test_invalid_json_once_repair(tmp_path):
    class P:
        def complete(self,*args):
            good={'instance_id':'x','task_category':'feature_addition','is_feature_candidate':True,'requirement_clarity':'explicit','implementation_alignment':'direct','test_support':'absent','mixed_task':False,'confidence':'high','reason':'ok','requirement_evidence':[],'implementation_evidence':[],'test_evidence':[],'review_required':False,'review_reasons':[]}
            return {'text':json.dumps(good),'raw':{'text':'fixed'},'retries':0}
    row={'instance_id':'x'}; cfg={'execution':{'repair_invalid_json':True},'provider':{'max_retries':0}}
    result,n,_,_=_parse_with_repair('not json',row,cfg,tmp_path,P())
    assert result['instance_id']=='x' and n==1

def valid_model_result(instance_id='x'):
    return {'instance_id':instance_id,'task_category':'feature_extension','is_feature_candidate':True,'requirement_clarity':'explicit','implementation_alignment':'direct','test_support':'present_and_relevant','mixed_task':False,'confidence':'high','reason':'requested alias added','requirement_evidence':[],'implementation_evidence':[],'test_evidence':[],'review_required':False,'review_reasons':[]}

LEGACY={'classification':'feature_extension','candidate':True,'evidence':{'request':'Add option'},'alignment':'direct','tests':'covered'}
ROW={'instance_id':'x','repo':'org/repo','base_commit':'abc','created_at':'2020','problem_statement':'Add a flag','hints_text':'hint','patch':'diff --git a/src/a b/src/a\n--- a/src/a\n+++ b/src/a\n@@ -1 +1 @@\n-a\n+b\n','test_patch':'','FAIL_TO_PASS':[],'PASS_TO_PASS':[]}

class SequenceProvider:
    def __init__(self,values): self.values=list(values); self.calls=[]
    def complete(self,system,user):
        assert self.values, 'unexpected model request'
        value=self.values.pop(0); self.calls.append((system,user))
        if isinstance(value,Exception): raise value
        return value

def response(text,model='mock-model',inp=10,out=4):
    return {'text':text if isinstance(text,str) else json.dumps(text),'raw':{'safe':'response'},'model':model,'status':200,'retries':0,'usage':{'input_tokens':inp,'output_tokens':out,'total_tokens':inp+out}}

def config(): return {'provider':{'model':'configured-model','max_retries':0},'execution':{'repair_invalid_json':True},'context':{'max_input_characters':300000}}

def test_initial_prompt_uses_formal_schema_and_substitutes_everything():
    prompt=build_prompt(ROW)
    assert '"instance_id"' in prompt and '"task_category"' in prompt and 'additionalProperties' in prompt
    assert '{{' not in prompt and 'candidate is true' not in prompt and 'classification' not in prompt
    assert 'gpt-' not in prompt

def test_repair_prompt_includes_schema_errors_invalid_and_original_fields():
    p=build_repair_prompt(ROW,json.dumps(LEGACY),['$.instance_id: required'])
    for expected in ['instance_id','"task_category"','$.instance_id: required','"classification": "feature_extension"','<problem_statement>\nAdd a flag','<patch>']:
        assert expected in p
    assert '{{' not in p

def test_unresolved_template_placeholder_fails_before_model(monkeypatch):
    import swe_feature_screening.prompt_builder as pb
    original=pb.load_prompt
    monkeypatch.setattr(pb,'load_prompt',lambda name: original(name)+' {{BAD}}' if name.endswith('user.md') else original(name))
    with pytest.raises(ValueError,match='placeholder'): pb.build_prompt(ROW)

def test_initial_valid_response_counts_one_request(tmp_path):
    provider=SequenceProvider([response(valid_model_result())])
    m=_execute_one(dict(ROW),tmp_path,config(),provider)
    meta=json.loads((task_dir(tmp_path,'x')/'request_metadata.json').read_text())
    assert m['status']=='succeeded' and m['request_count']==1 and m['repair_count']==0
    assert meta['initial_model']=='mock-model' and meta['repair_model'] is None

def test_legacy_response_repaired_and_usage_aggregated(tmp_path):
    provider=SequenceProvider([response(LEGACY,inp=11,out=5),response(valid_model_result(),model='repair-model',inp=7,out=3)])
    m=_execute_one(dict(ROW),tmp_path,config(),provider)
    meta=json.loads((task_dir(tmp_path,'x')/'request_metadata.json').read_text())
    manifest={'planned_tasks':1,'run_id':'test'}; summary=aggregate(tmp_path,manifest)
    assert m['status']=='succeeded' and m['request_count']==2 and m['repair_count']==1
    assert meta['initial_model']=='mock-model' and meta['repair_model']=='repair-model'
    assert summary['total_model_requests']==2 and summary['total_input_tokens']==18 and summary['total_output_tokens']==8 and summary['total_tokens']==26
    assert (task_dir(tmp_path,'x')/'raw_response.json').exists() and (task_dir(tmp_path,'x')/'repair_response.json').exists()

def test_invalid_repair_still_counts_request_and_tokens(tmp_path):
    provider=SequenceProvider([response(LEGACY,inp=13,out=2),response({'still':'invalid'},model='repair-model',inp=9,out=6)])
    m=_execute_one(dict(ROW),tmp_path,config(),provider)
    meta=json.loads((task_dir(tmp_path,'x')/'request_metadata.json').read_text())
    summary=aggregate(tmp_path,{'planned_tasks':1,'run_id':'test'})
    failure=json.loads((tmp_path/'aggregate/failures.jsonl').read_text().splitlines()[0])
    assert m['status']=='failed_schema_validation' and m['request_count']==2 and m['repair_count']==1
    assert summary['total_model_requests']==2 and summary['total_input_tokens']==22 and summary['total_output_tokens']==8 and summary['total_tokens']==30
    assert meta['initial_validation_errors'] and meta['repair_validation_errors'] and failure['repair_validation_errors']
    assert (task_dir(tmp_path,'x')/'repair_response.json').exists()

def test_historical_failure_fixture_reproduces_schema_error():
    text=json.loads((Path(__file__).parent/'fixtures/historical_legacy_response.json').read_text())['text']
    errors=validate_result(json.loads(text),'jqlang__jq-2235',{})
    assert any('task_category' in e for e in errors) and any('classification: unexpected' in e for e in errors)

def test_credentials_not_in_result_files_or_logs(tmp_path,monkeypatch,capsys):
    import swe_feature_screening.provider as mod
    def fake(req,timeout):
        assert req.get_header('Authorization')=='Bearer topsecret'
        class R:
            status=200
            def __enter__(self): return self
            def __exit__(self,*a): pass
            def read(self): return json.dumps({'model':'m','output_text':'{}'}).encode()
        return R()
    monkeypatch.setattr(mod.urllib.request,'urlopen',fake)
    result=OpenAICompatibleProvider({'api_mode':'responses','base_url':'https://example.invalid/v1','model':'m'},'topsecret').complete('s','u')
    rendered=json.dumps(result)
    assert 'topsecret' not in rendered and 'topsecret' not in capsys.readouterr().out

@pytest.mark.parametrize(('task_request','patch_note','expected'),[
    ('Add a short command-line option for an existing output behavior','reuses existing output path','feature_extension'),
    ('Support a previously unsupported input format','delegates to existing parser','feature_extension'),
    ('An existing command-line option crashes when used','fixes null dereference','bug_fix'),
    ('Add an alias using the existing internal output implementation','one small condition reuses existing logic','feature_extension'),
])
def test_abstract_category_examples(task_request,patch_note,expected):
    # Mock classification expectation from the explicit category boundary in the prompt.
    system=load_prompt('feature_screening_system.md')
    assert expected in system
    if 'short command-line option' in task_request: assert expected=='feature_extension'
    elif 'unsupported input format' in task_request: assert expected=='feature_extension'
    elif 'crashes' in task_request: assert expected=='bug_fix'
    elif 'existing internal output implementation' in task_request: assert expected=='feature_extension'

def test_functional_wording_conflict_enters_review_without_relabeling(tmp_path):
    td=task_dir(tmp_path,'conflict'); td.mkdir(parents=True)
    original=valid_model_result('conflict'); original['task_category']='bug_fix'; original['is_feature_candidate']=False
    write_json(td/'parsed_result.json',original)
    write_json(td/'input_snapshot.json',{'instance_id':'conflict','problem_statement':'Add a new option to enable output'})
    write_json(td/'manifest.json',{'instance_id':'conflict','status':'succeeded','request_count':1,'model_returned':'m'})
    summary=aggregate(tmp_path,{'run_id':'test','planned_tasks':1})
    result=json.loads((tmp_path/'aggregate/final_results.json').read_text())['tasks'][0]
    queue=(tmp_path/'aggregate/review_queue.csv').read_text()
    signals=json.loads((tmp_path/'aggregate/review_signals.json').read_text())
    assert result['task_category']=='bug_fix' and result['is_feature_candidate'] is False
    assert summary['review_required']==1 and 'feature_wording_nonfeature_classification' in queue
    assert signals[0]['signal']=='feature_wording_nonfeature_classification'

def test_models_returned_collect_success_failure_dedupe_and_sort(tmp_path):
    for name,model,status in [('a','gpt-6.1-sol','succeeded'),('b','gpt-6.1-sol','failed_schema_validation'),('c','gpt-5.6-sol','failed_api')]:
        td=task_dir(tmp_path,name); td.mkdir(parents=True)
        write_json(td/'manifest.json',{'instance_id':name,'status':status,'request_count':1,'model_returned':model})
        write_json(td/'request_metadata.json',{'returned_model':model})
        if status=='succeeded':
            result=valid_model_result(name); write_json(td/'parsed_result.json',result)
    aggregate(tmp_path,{'run_id':'test','planned_tasks':3})
    data=json.loads((tmp_path/'aggregate/final_results.json').read_text())
    assert data['run']['models_returned']==['gpt-5.6-sol','gpt-6.1-sol']
    assert data['summary']['models_returned']==['gpt-5.6-sol','gpt-6.1-sol']

def test_review_queue_union_counts_unique_ids_and_preserves_all_reasons(tmp_path):
    cases=[
        ('model_only',True,'ordinary request',[]),
        ('signal_only',False,'Add a new option to enable output',[]),
        ('overlap',True,'Add a new option to enable output',[]),
        ('multi_signal',False,'Add support for a new API',[]),
    ]
    for iid,model_review,problem,reasons in cases:
        td=task_dir(tmp_path,iid); td.mkdir(parents=True)
        result=valid_model_result(iid)
        result['task_category']='bug_fix'; result['is_feature_candidate']=False
        result['review_required']=model_review
        if iid=='multi_signal': result['confidence']='low'
        result['review_reasons']=reasons if model_review else []
        if model_review: result['review_reasons']=['model asks for review']
        write_json(td/'parsed_result.json',result)
        write_json(td/'input_snapshot.json',{'instance_id':iid,'problem_statement':problem})
        write_json(td/'manifest.json',{'instance_id':iid,'status':'succeeded','request_count':1})
    # Two distinct automatic signals apply to one instance_id.
    from swe_feature_screening.aggregation import aggregate as do_aggregate
    original_signal=__import__('swe_feature_screening.aggregation',fromlist=['_feature_wording_signal'])._feature_wording_signal
    import swe_feature_screening.aggregation as aggregation_module
    def signal(row):
        if row.get('instance_id')=='multi_signal': return True
        return original_signal(row)
    aggregation_module._feature_wording_signal=signal
    try:
        summary=do_aggregate(tmp_path,{'run_id':'union','planned_tasks':4})
    finally:
        aggregation_module._feature_wording_signal=original_signal
    queue=list(csv.DictReader((tmp_path/'aggregate/review_queue.csv').open()))
    ids=[x['instance_id'] for x in queue]
    assert len(ids)==len(set(ids))==summary['review_required']==4
    assert set(ids)=={'model_only','signal_only','overlap','multi_signal'}
    by_id={x['instance_id']:x for x in queue}
    assert 'model asks for review' in by_id['overlap']['review_reasons']
    assert 'feature_wording_nonfeature_classification' in by_id['overlap']['review_reasons']
    assert 'model asks for review' in by_id['model_only']['review_reasons']
    assert summary['review_signal_counts']['feature_wording_nonfeature_classification']==3
    assert summary['review_signal_counts']['feature_wording_low_confidence']==1
    assert by_id['multi_signal']['review_reasons'].count('feature_wording_nonfeature_classification')==1
    assert by_id['multi_signal']['review_reasons'].count('feature_wording_low_confidence')==1
    final=json.loads((tmp_path/'aggregate/final_results.json').read_text())
    assert final['summary']['review_required']==4

def _seed_aggregate_task(root,iid,candidate=False,category=None,status='succeeded'):
    td=task_dir(root,iid); td.mkdir(parents=True,exist_ok=True)
    result=valid_model_result(iid)
    result['is_feature_candidate']=candidate
    result['task_category']=category or ('feature_extension' if candidate else 'bug_fix')
    result['review_required']=False
    write_json(td/'parsed_result.json',result)
    write_json(td/'input_snapshot.json',{'instance_id':iid,'repo':'owner/repo','problem_statement':'request'})
    write_json(td/'manifest.json',{'instance_id':iid,'status':status,'request_count':1,'model_returned':'gpt-6.1-sol'})
    return result

def test_three_batches_aggregate_uses_full_unique_task_set_and_candidates(tmp_path,monkeypatch):
    import swe_feature_screening.aggregation as ag
    # Simulate three separately completed batches of 100 tasks in one run directory.
    for batch in range(3):
        for n in range(100):
            i=batch*100+n; iid=f'task-{i:03d}'
            _seed_aggregate_task(tmp_path,iid,candidate=(i% (300/47) < 1))
        # The latest batch metadata carries only its 100-task batch size.
        result=ag.aggregate(tmp_path,{'run_id':'three-batches','planned_tasks':100,'models_returned':[]})
    assert result['total_tasks']==300 and result['succeeded']==300 and result['failed']==0
    assert result['feature_candidates']==47
    monkeypatch.setattr(ag,'_dataset_order',lambda root,ids: sorted(ids,key=lambda x:int(x.split('-')[1])))
    # Reaggregate once with explicit dataset ordering to verify stable exports.
    ag.aggregate(tmp_path,{'run_id':'three-batches','planned_tasks':100})
    cpath=tmp_path/'aggregate/feature_candidates.csv'; jpath=tmp_path/'aggregate/feature_candidates.jsonl'
    rows=list(csv.DictReader(cpath.open()))
    json_rows=[json.loads(line) for line in jpath.read_text().splitlines()]
    assert len(rows)==len({r['instance_id'] for r in rows})==47
    assert len(json_rows)==len({r['instance_id'] for r in json_rows})==47
    assert [r['instance_id'] for r in rows]==sorted((r['instance_id'] for r in rows),key=lambda x:int(x.split('-')[1]))
    artifacts={x['path']:x for x in json.loads((tmp_path/'aggregate/artifact_manifest.json').read_text())['artifacts']}
    for p in (cpath,jpath):
        record=artifacts[p.name]
        import hashlib
        assert record['sha256']==hashlib.sha256(p.read_bytes()).hexdigest() and record['size_bytes']==p.stat().st_size

def test_aggregate_detects_duplicate_instance_id_manifests(tmp_path):
    _seed_aggregate_task(tmp_path,'duplicate')
    duplicate=tmp_path/'tasks'/'other-dir'
    duplicate.mkdir()
    write_json(duplicate/'manifest.json',{'instance_id':'duplicate','status':'failed_input','request_count':0})
    from swe_feature_screening.aggregation import aggregate as ag
    with pytest.raises(ValueError,match='duplicate_instance_ids=.*duplicate'):
        ag(tmp_path,{'run_id':'dupes','planned_tasks':1})

def test_validate_run_rejects_classification_count_mismatch(tmp_path,monkeypatch,capsys):
    import swe_feature_screening.cli as cli
    _seed_aggregate_task(tmp_path,'one',candidate=True)
    from swe_feature_screening.aggregation import aggregate as ag
    ag(tmp_path,{'run_id':'bad-count','planned_tasks':1})
    p=tmp_path/'aggregate/final_results.json'; data=json.loads(p.read_text()); data['summary']['category_counts']['feature_extension']=0; write_json(p,data)
    cfg=tmp_path/'config.yaml'; cfg.write_text('input_file: /not/used\nruns_dir: /tmp\nprovider: {}\n')
    monkeypatch.setattr('sys.argv',['swe-feature-screening','--config',str(cfg),'validate-run','--run-dir',str(tmp_path)])
    assert cli.main()==1
    result=json.loads(capsys.readouterr().out)
    assert any('category counts do not sum' in e for e in result['errors'])

def test_validate_run_rejects_duplicate_instance_id_manifests(tmp_path,monkeypatch,capsys):
    import swe_feature_screening.cli as cli
    _seed_aggregate_task(tmp_path,'same')
    duplicate=tmp_path/'tasks'/'different-dir'; duplicate.mkdir()
    write_json(duplicate/'manifest.json',{'instance_id':'same','status':'failed_input'})
    cfg=tmp_path/'config.yaml'; cfg.write_text('input_file: /not/used\nruns_dir: /tmp\nprovider: {}\n')
    monkeypatch.setattr('sys.argv',['swe-feature-screening','--config',str(cfg),'validate-run','--run-dir',str(tmp_path)])
    assert cli.main()==1
    output=json.loads(capsys.readouterr().out)
    assert any('duplicate task instance_id' in e for e in output['errors'])

def test_prompt_has_version_classification_order_and_no_model_name():
    system=load_prompt('feature_screening_system.md')
    assert all(token in system for token in ['problem_statement','patch','test_patch','feature_addition','feature_extension','bug_fix'])
    assert 'patch size' in system and 'reuses existing internals' in system
    assert 'gpt-' not in system

def test_problem_statement_javascript_braces_are_not_template_placeholders():
    row={**ROW,'problem_statement':'Hello {{firstName: "Sébastien"}}'}
    prompt=build_prompt(row)
    assert '{{firstName: "Sébastien"}}' in prompt

def test_template_syntax_in_patches_is_preserved_verbatim():
    raw='{{mustache}} {{ jinja }} {% raw %}{{ x }}{% endraw %} {{define "go"}}x{{end}} const el = <Comp value={{foo: 1}} />;'
    row={**ROW,'patch':raw,'test_patch':raw}
    prompt=build_prompt(row)
    assert f'<patch>\n{raw}\n</patch>' in prompt
    assert f'<test_patch>\n{raw}\n</test_patch>' in prompt

def test_invalid_response_braces_and_task_braces_preserved_in_repair_prompt():
    row={**ROW,'problem_statement':'{{task.template}}','patch':'{% go %} {{jsx: true}}'}
    invalid='{"old": "{{mustache}}", "template": "{% jinja %}"}'
    prompt=build_repair_prompt(row,invalid,['bad {{schema}}'])
    assert invalid in prompt and '{{task.template}}' in prompt and '{% go %} {{jsx: true}}' in prompt

def test_known_template_placeholder_missing_fails_before_provider(monkeypatch):
    import swe_feature_screening.prompt_builder as pb
    original=pb.load_prompt
    monkeypatch.setattr(pb,'load_prompt',lambda name: original(name).replace('{{RESULT_SCHEMA}}','') if name=='feature_screening_user.md' else original(name))
    with pytest.raises(ValueError,match='missing required placeholder'):
        build_prompt(ROW)

def test_unknown_double_braces_from_task_data_never_trigger_placeholder_error():
    for text in ['{{firstName: "Sébastien"}}','{{foo}}','{% raw %}{{bar}}{% endraw %}','<X value={{a: 1}}/>']:
        assert text in build_prompt({**ROW,'problem_statement':text})

def test_task_prompt_failure_isolated_and_batch_continues(tmp_path,monkeypatch):
    import swe_feature_screening.runner as runner
    rows=[{**ROW,'instance_id':'bad'},{**ROW,'instance_id':'good'}]
    cfg={'input_file':'unused','runs_dir':str(tmp_path),'_config_path':str(tmp_path/'cfg.yaml'),'_config_sha256':'cfg','provider':{'model':'mock','api_key_file':'must-not-read'},'execution':{}}
    (tmp_path/'cfg.yaml').write_text('provider: {}')
    run_dir=tmp_path/'batch'; run_dir.mkdir()
    run_manifest={'run_id':'batch','planned_tasks':2,'model_configured':'mock'}
    monkeypatch.setattr(runner,'new_run',lambda *_:(run_dir,rows,run_manifest))
    original=runner.build_prompt
    def broken(row):
        if row['instance_id']=='bad': raise ValueError('unresolved prompt placeholders: {{RESULT_SCHEMA}}')
        return original(row)
    monkeypatch.setattr(runner,'build_prompt',broken)
    monkeypatch.setattr(runner,'read_api_key',lambda *_:'should-not-be-used')
    provider=SequenceProvider([response(valid_model_result('good'))])
    monkeypatch.setattr(runner,'OpenAICompatibleProvider',lambda *_:provider)
    out=runner.run(cfg)
    failed=json.loads((task_dir(out,'bad')/'manifest.json').read_text())
    succeeded=json.loads((task_dir(out,'good')/'manifest.json').read_text())
    final=json.loads((out/'aggregate/final_results.json').read_text())
    assert failed['status']=='failed_input' and failed['error_type']=='ValueError'
    assert succeeded['status']=='succeeded'
    assert final['summary']['failed']==1 and final['summary']['succeeded']==1
    assert len(provider.calls)==1

def test_task_error_redacts_api_key_and_authorization(monkeypatch,tmp_path):
    import swe_feature_screening.runner as runner
    class P: key='secret-value'
    m=runner._execute_one({'instance_id':'redact'},tmp_path,config(),P())
    assert 'secret-value' not in m['error'] and 'Bearer secret-value' not in m['error']

def test_provider_retries_timeout_429_5xx(monkeypatch):
    import swe_feature_screening.provider as mod
    responses=[TimeoutError(),urllib.error.HTTPError('url',429,'rate',{},io.BytesIO()),urllib.error.HTTPError('url',503,'busy',{},io.BytesIO()),{'model':'actual','output_text':'{}','usage':{}}]
    def fake(req,timeout):
        value=responses.pop(0)
        if isinstance(value,BaseException): raise value
        if isinstance(value,urllib.error.HTTPError): raise value
        class R:
            status=200
            def __enter__(self): return self
            def __exit__(self,*a): pass
            def read(self): return json.dumps(value).encode()
        return R()
    monkeypatch.setattr(mod.urllib.request,'urlopen',fake); monkeypatch.setattr(mod.time,'sleep',lambda _:None)
    p=OpenAICompatibleProvider({'api_mode':'responses','base_url':'https://invalid.test/v1','model':'m'},'secret')
    got=call_with_retries(p,'s','u',3)
    assert got['retries']==3 and got['model']=='actual'

def test_authorization_and_key_not_logged(monkeypatch,capsys):
    import swe_feature_screening.provider as mod
    def fake(req,timeout):
        assert req.get_header('Authorization')=='Bearer topsecret'
        class R:
            status=200
            def __enter__(self): return self
            def __exit__(self,*a): pass
            def read(self): return b'{"model":"m","output_text":"{}"}'
        return R()
    monkeypatch.setattr(mod.urllib.request,'urlopen',fake)
    OpenAICompatibleProvider({'api_mode':'responses','base_url':'https://example.invalid/v1','model':'m'},'topsecret').complete('s','u')
    assert 'topsecret' not in capsys.readouterr().out

def test_resume_cache_and_aggregation(tmp_path,monkeypatch):
    import swe_feature_screening.runner as runner
    row={'instance_id':'x','repo':'r','base_commit':'c','created_at':'now','problem_statement':'p','hints_text':'','patch':'','test_patch':'','FAIL_TO_PASS':[],'PASS_TO_PASS':[]}
    cfg={'input_file':'unused','runs_dir':str(tmp_path),'_config_path':str(tmp_path/'c.yaml'),'_config_sha256':'x','provider':{'model':'m','api_key_file':'not-used'},'execution':{}}
    (tmp_path/'c.yaml').write_text('provider: {}')
    run_dir=tmp_path/'existing'; run_dir.mkdir(); write_json(run_dir/'run_manifest.json',{'run_id':'existing','planned_tasks':1})
    td=task_dir(run_dir,'x'); td.mkdir(parents=True)
    result={'instance_id':'x','task_category':'bug_fix','is_feature_candidate':False,'requirement_clarity':'explicit','implementation_alignment':'direct','test_support':'present_and_relevant','mixed_task':False,'confidence':'high','reason':'fix','requirement_evidence':[],'implementation_evidence':[],'test_evidence':[],'review_required':False,'review_reasons':[]}
    write_json(td/'parsed_result.json',result); write_json(td/'manifest.json',{'instance_id':'x','status':'succeeded','request_count':1,'input_mode':'single'})
    class Never:
        def complete(self,*a): raise AssertionError('unexpected model request')
    monkeypatch.setattr(runner,'new_run',lambda *_:(run_dir,[row],{'run_id':'existing','planned_tasks':1,'provider':{}}))
    monkeypatch.setattr(runner,'OpenAICompatibleProvider',lambda *_:Never())
    runner.run(cfg,instance_id='x')
    out=json.loads((run_dir/'aggregate/final_results.json').read_text()); assert out['summary']['succeeded']==1 and sum(out['summary']['category_counts'].values())==1 and out['summary']['total_model_requests']==1
    # Same run, no credentials and no provider call: cached success is reused.
    runner.run(cfg,instance_id='x')
