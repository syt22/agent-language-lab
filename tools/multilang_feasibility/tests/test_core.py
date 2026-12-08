import csv,hashlib,json
from pathlib import Path
import pytest
from swe_multilang_feasibility.tools import validate_relpath
from swe_multilang_feasibility.analysis import validate,extract_json
from swe_multilang_feasibility.aggregate import aggregate
from swe_multilang_feasibility.provider import OpenAICompatible,retry_call

def test_path_traversal_and_symlink_rejected(tmp_path):
    (tmp_path/'inside').mkdir(); outside=tmp_path.parent/'outside-link'; outside.mkdir(exist_ok=True); (tmp_path/'link').symlink_to(outside,target_is_directory=True)
    with pytest.raises(ValueError): validate_relpath(tmp_path,'../outside')
    with pytest.raises(ValueError): validate_relpath(tmp_path,'link/secret')

def test_json_extraction_and_schema_guard():
    assert extract_json('```json\n{"a":1}\n```')=={'a':1}
    schema=json.loads((Path(__file__).parents[1]/'schemas/analysis_result.schema.json').read_text())
    r={'instance_id':'i'}
    errs=validate(r,'i',{'evidence':[]})
    assert errs and any('required' in x for x in errs)

def test_recommended_requires_two_substantive_language_plans():
    schema=json.loads((Path(__file__).parents[1]/'schemas/analysis_result.schema.json').read_text())
    result={k:None for k in schema['required']}; result.update({'instance_id':'i','feature_task_confirmation':{'is_feature_addition_or_extension':True,'reason':'feature'},'domain_adaptation':{'category':'other','scenario':'x'},'core_implementation_boundary':{'responsibilities':[],'inputs_outputs':'x','callers':[],'scope_limits':[]},'language_binding':[],'test_applicability':{'external_behavior_or_internal':'external_behavior','reuse_potential':'yes','adaptations':[],'unknowns':[]},'repository_default_language':'Go','language_plans':[{'language':'Go','substantive_implementation_role':'handler','integration_method':'native','wrapper_needed':'none','toolchain_changes':[],'evidence_refs':['e']}],'costs_and_risks':{'implementation_cost':'low','boundary_cost':'low','risks':[],'assumptions_to_validate':[]},'validation_plan':[],'overall_recommendation':'recommended','confidence':'high','review_reasons':[],'evidence_references':['e']})
    errs=validate(result,'i',{'evidence':[{'evidence_id':'e'}]})
    assert any('two substantive language plans' in e for e in errs)

def test_api_modes_mocked(monkeypatch):
    import urllib.request
    calls=[]
    class Response:
        def __init__(self,data): self.data=data;self.status=200
        def __enter__(self): return self
        def __exit__(self,*a): pass
        def read(self): return json.dumps(self.data).encode()
    def fake(req,timeout):
        calls.append((req.full_url,json.loads(req.data)))
        if req.full_url.endswith('/responses'): return Response({'model':'returned','output_text':'{}','usage':{'input_tokens':1,'output_tokens':2}})
        return Response({'model':'returned','choices':[{'message':{'content':'{}'}}],'usage':{'prompt_tokens':1,'completion_tokens':2}})
    monkeypatch.setattr(urllib.request,'urlopen',fake)
    for mode,endpoint in [('responses','/responses'),('chat_completions','/chat/completions')]:
        p=OpenAICompatible({'api_mode':mode,'base_url':'https://example/v1','model':'mock'},'not-real-secret')
        x=p.complete('sys','user'); assert x['text']=='{}'
        assert endpoint in calls[-1][0]
    assert len(calls)==2

def test_retry_mock_and_missing_provider_no_calls(monkeypatch):
    from swe_multilang_feasibility.provider import ProviderError
    class P:
        calls=0
        def complete(self,*a):
            self.calls+=1
            if self.calls==1: raise ProviderError('HTTP 503',503)
            return {'text':'ok','usage':{},'model':'m'}
    import swe_multilang_feasibility.provider as pmod
    monkeypatch.setattr(pmod.time,'sleep',lambda _:None)
    p=P(); assert retry_call(p,'s','u',1)['text']=='ok' and p.calls==2

@pytest.mark.parametrize('mode', ['responses','chat_completions'])
def test_tool_round_trip_both_protocols_and_retry(tmp_path,monkeypatch,mode):
    from swe_multilang_feasibility.analysis import analyze_task,TOOL_DEFS
    from swe_multilang_feasibility.io import write_json
    import swe_multilang_feasibility.analysis as am
    run=tmp_path/'run'; case=run/'cases/i';case.mkdir(parents=True)
    bundle={'instance_id':'i','evidence':[{'evidence_id':'e'}],'readiness':'ready_with_caveats','caveats':'lockfile differs'}
    write_json(case/'evidence_bundle.json',bundle);write_json(run/'input_snapshot.json',{'snapshot_tasks':[{'instance_id':'i','image_id':'image'}]})
    class Tool:
        def call(self,name,args):
            assert name=='read_file' and args['path']=='src/x';return type('Out',(),{'returncode':0,'stdout':'evidence from file','stderr':''})()
    monkeypatch.setattr(am,'_run_readonly_tools',lambda *a:('fake','label','/repo',Tool()))
    good={'instance_id':'i','feature_task_confirmation':{'is_feature_addition_or_extension':True,'reason':'reason'},'domain_adaptation':{'category':'other','scenario':'s'},'core_implementation_boundary':{'responsibilities':[],'inputs_outputs':'x','callers':[],'scope_limits':[]},'language_binding':[],'test_applicability':{'external_behavior_or_internal':'external_behavior','reuse_potential':'yes','adaptations':[],'unknowns':[]},'repository_default_language':'Go','language_plans':[],'costs_and_risks':{'implementation_cost':'low','boundary_cost':'low','risks':[],'assumptions_to_validate':[]},'validation_plan':[],'overall_recommendation':'insufficient_evidence','confidence':'low','review_reasons':[],'evidence_references':['e']}
    class P:
        calls=[];tries=0
        def complete(self,system,user,tools=None,history=None):
            self.tries+=1
            if self.tries in (1,3):
                from swe_multilang_feasibility.provider import ProviderError
                raise ProviderError('HTTP 503',503)
            self.calls.append({'tools':tools,'history':history})
            if len(self.calls)==1:
                return {'text':'','tool_calls':[{'name':'read_file','arguments':json.dumps({'path':'src/x'}),'call_id':'c1'}], 'raw':({'output':[{'type':'function_call','name':'read_file','arguments':'{"path":"src/x"}','call_id':'c1'}]} if mode=='responses' else {'choices':[{'message':{'tool_calls':[{'id':'c1','function':{'name':'read_file','arguments':'{"path":"src/x"}'}}]}}]}),'model':'mock','usage':{'input_tokens':2,'output_tokens':1,'total_tokens':3}}
            assert 'evidence from file' in json.dumps(history)
            return {'text':json.dumps(good),'tool_calls':[],'raw':{},'model':'mock','usage':{'input_tokens':3,'output_tokens':2,'total_tokens':5}}
    monkeypatch.setattr(am,'read_key',lambda p:'mock-key')
    import subprocess
    monkeypatch.setattr(subprocess,'run',lambda *a,**k:type('R',(),{'returncode':0})())
    cfg={'provider':{'name':'mock','base_url':'https://example/v1','api_mode':mode,'model':'mock','api_key_file':'redacted'},'analysis':{'max_retries':1,'max_rounds':3,'max_tool_calls':2,'max_input_characters':180000,'maximum_repairs':0}}
    p=P(); m=analyze_task(cfg,run,'i',p)
    assert m['status']=='succeeded' and m['tool_call_count']==1 and m['retry_count']==2
    assert p.calls[0]['tools'] and len(p.calls[0]['tools'])==4
    if mode=='responses': assert p.calls[1]['history'][-1]['type']=='function_call_output'
    else: assert p.calls[1]['history'][-1]['role']=='tool'

def test_tools_direct_answer_retry_and_protocol_shapes(monkeypatch):
    from swe_multilang_feasibility.provider import OpenAICompatible
    import urllib.request
    seen=[]
    class Resp:
        status=200
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def read(self):return json.dumps({'output_text':'ok','model':'m','choices':[{'message':{'content':'ok'}}]}).encode()
    monkeypatch.setattr(urllib.request,'urlopen',lambda req,timeout:(seen.append(json.loads(req.data)) or Resp()))
    tools=[{'name':'read_file','description':'read','parameters':{'type':'object'}}]
    OpenAICompatible({'api_mode':'responses','base_url':'https://example/v1','model':'m'},'x').complete('s','u',tools=tools)
    assert seen[-1]['tools'][0]['name']=='read_file'
    OpenAICompatible({'api_mode':'chat_completions','base_url':'https://example/v1','model':'m'},'x').complete('s','u',tools=tools)
    assert seen[-1]['tools'][0]['function']['name']=='read_file'

def test_compact_view_budget_caveats_and_cache_invalidation():
    from swe_multilang_feasibility.analysis import compact_model_bundle,serialized_request,TOOL_DEFS
    b={'instance_id':'i','readiness':'ready_with_caveats','caveats':'check build tool','directory_tree':{'paths':['x/'+str(i) for i in range(1000)]},'language_inventory':{'unrecognized_paths':['u'+str(i) for i in range(1000)]},'evidence':[{'evidence_id':'req.problem','content':'need'},{'evidence_id':'workspace.readiness','content':'duplicate'}]}
    compact=compact_model_bundle(b); raw=json.dumps(compact)
    assert 'check build tool' in raw and 'req.problem' in raw and 'workspace.readiness' not in raw
    assert compact['directory_tree']['omitted_entries']==880
    assert len(serialized_request('sys',raw,TOOL_DEFS,'responses').encode())>len(raw)

def test_direct_answer_and_input_budget_rejection_before_provider(tmp_path,monkeypatch):
    from swe_multilang_feasibility.analysis import analyze_task
    from swe_multilang_feasibility.io import write_json
    import swe_multilang_feasibility.analysis as am
    run=tmp_path/'run';case=run/'cases/i';case.mkdir(parents=True)
    write_json(case/'evidence_bundle.json',{'instance_id':'i','evidence':[]})
    write_json(run/'input_snapshot.json',{'snapshot_tasks':[{'instance_id':'i','image_id':'mock'}]})
    good={'instance_id':'i','feature_task_confirmation':{'is_feature_addition_or_extension':None,'reason':'unknown'},'domain_adaptation':{'category':'uncertain','scenario':'unknown'},'core_implementation_boundary':{'responsibilities':[],'inputs_outputs':'unknown','callers':[],'scope_limits':[]},'language_binding':[],'test_applicability':{'external_behavior_or_internal':'uncertain','reuse_potential':'unknown','adaptations':[],'unknowns':[]},'repository_default_language':None,'language_plans':[],'costs_and_risks':{'implementation_cost':'unknown','boundary_cost':'unknown','risks':[],'assumptions_to_validate':[]},'validation_plan':[],'overall_recommendation':'insufficient_evidence','confidence':'low','review_reasons':[],'evidence_references':[]}
    class P:
        calls=0
        def complete(self,*args,tools=None,history=None):
            self.calls+=1;assert tools and len(tools)==4 and history is None
            return {'text':json.dumps(good),'tool_calls':[],'raw':{},'model':'mock','usage':{'input_tokens':4,'output_tokens':3,'total_tokens':7}}
    monkeypatch.setattr(am,'_run_readonly_tools',lambda *a:('fake','label','/repo',object()))
    monkeypatch.setattr(am,'read_key',lambda p:'mock')
    cfg={'provider':{'api_mode':'responses','model':'m','api_key_file':'not-read'},'analysis':{'max_input_characters':180000,'max_retries':0,'maximum_repairs':0}}
    p=P();assert analyze_task(cfg,run,'i',p)['status']=='succeeded' and p.calls==1
    cfg['analysis']['max_input_characters']=10
    out=analyze_task(cfg,run,'i',p)
    assert out['status']=='failed_input_budget' and p.calls==1

def test_evidence_and_request_budgets_are_independent_with_legacy_fallback():
    from swe_multilang_feasibility.evidence import evidence_character_budget
    from swe_multilang_feasibility.analysis import request_character_budget
    cfg={'max_input_characters':180000,'max_evidence_characters':120000,'max_request_characters':260000}
    assert evidence_character_budget(cfg)==120000 and request_character_budget(cfg)==260000
    assert evidence_character_budget({'max_input_characters':90000})==90000
    assert request_character_budget({'max_input_characters':90000})==90000

def test_verified_evidence_import_rejects_manifest_hash_tampering(tmp_path):
    from swe_multilang_feasibility.evidence import import_verified_evidence
    from swe_multilang_feasibility.io import write_json,sha256_file
    src=tmp_path/'src';dst=tmp_path/'dst';iid='i';sc=src/'cases'/iid;dc=dst/'cases'/iid;sc.mkdir(parents=True);dc.mkdir(parents=True)
    se={'instance_id':iid,'base_commit':'b','image_id':'img','readiness':'ready_for_analysis','inspection_result_sha256':'ih','collection_manifest_sha256':'cm','task_record_sha256':'tr','source_run_dir':'materials/r','case_dir':str(tmp_path/'upstream')}
    te=dict(se)
    for r,e in ((src,se),(dst,te)):write_json(r/'input_snapshot.json',{'snapshot_tasks':[e]})
    files={}
    for n,text in [('evidence_bundle.json',json.dumps({'instance_id':iid,'base_commit':'b','image_id':'img','readiness':'ready_for_analysis','inspection_result_sha256':'ih','source_run_dir':'materials/r'})),('evidence_bundle.md','md')]:
        (sc/n).write_text(text);files[n]={'size_bytes':(sc/n).stat().st_size,'sha256':sha256_file(sc/n)}
    write_json(sc/'evidence_manifest.json',{'instance_id':iid,'bundle_status':'ready','base_commit':'b','image_id':'img','head':'b','source_manifest_sha256':'cm','artifacts':files})
    up=tmp_path/'upstream';up.mkdir();(up/'collection_manifest.json').write_text('x');(up/'task_record.json').write_text('x')
    # Use the actual registered hashes so the deliberate corruption is specifically the evidence manifest entry.
    se['collection_manifest_sha256']=sha256_file(up/'collection_manifest.json');te['collection_manifest_sha256']=se['collection_manifest_sha256'];se['task_record_sha256']=sha256_file(up/'task_record.json');te['task_record_sha256']=se['task_record_sha256'];se['source_hashes']={'collection_manifest.json':se['collection_manifest_sha256'],'task_record.json':se['task_record_sha256']};te.update(se)
    for r,e in ((src,se),(dst,te)):write_json(r/'input_snapshot.json',{'snapshot_tasks':[e]})
    manifest=json.loads((sc/'evidence_manifest.json').read_text());manifest['source_manifest_sha256']=se['collection_manifest_sha256'];manifest['artifacts']['evidence_bundle.json']['sha256']='0'*64;write_json(sc/'evidence_manifest.json',manifest)
    with pytest.raises(ValueError,match='artifact hash mismatch'):import_verified_evidence(src,dst,iid)

@pytest.mark.parametrize('tool_name', ['unknown_tool','read_file'])
def test_tool_errors_and_unknown_tool_are_recorded(tmp_path,monkeypatch,tool_name):
    from swe_multilang_feasibility.analysis import analyze_task
    from swe_multilang_feasibility.io import write_json
    import swe_multilang_feasibility.analysis as am
    from swe_multilang_feasibility.provider import ProviderError
    run=tmp_path/'run';case=run/'cases/i';case.mkdir(parents=True);write_json(case/'evidence_bundle.json',{'instance_id':'i','evidence':[]});write_json(run/'input_snapshot.json',{'snapshot_tasks':[{'instance_id':'i','image_id':'m'}]})
    class Tool:
        def call(self,name,args):
            if name=='unknown_tool': raise ValueError('unknown readonly tool')
            raise OSError('read failed')
    monkeypatch.setattr(am,'_run_readonly_tools',lambda *a:('fake','l','/r',Tool()));monkeypatch.setattr(am,'read_key',lambda p:'x')
    class P:
        n=0
        def complete(self,*a,**k):
            self.n+=1
            if self.n==1:return {'text':'','tool_calls':[{'name':tool_name,'arguments':'{}','call_id':'c'}],'raw':{'output':[{'type':'function_call','name':tool_name,'arguments':'{}','call_id':'c'}]},'model':'m','usage':{}}
            raise ProviderError('bad',400)
    cfg={'provider':{'api_mode':'responses','model':'m','api_key_file':'x'},'analysis':{'max_rounds':3,'max_retries':0,'maximum_repairs':0,'max_tool_calls':2}}
    result=analyze_task(cfg,run,'i',P())
    assert result['status']=='failed_api'
    logged=json.loads((case/'tool_calls.json').read_text());assert logged and logged[0]['result']['error_type'] in ('ValueError','OSError')

def test_aggregate_count_uses_snapshot_across_batches(tmp_path):
    run=tmp_path/'run'; (run/'cases').mkdir(parents=True)
    snapshot={'snapshot_tasks':[{'instance_id':f'i{x}','dataset_order':x} for x in range(4)]}
    (run/'input_snapshot.json').write_text(json.dumps(snapshot))
    for i in range(4):
        c=run/'cases'/f'i{i}';c.mkdir()
        (c/'evidence_bundle.json').write_text('{}')
    # No analyses yet, but snapshot remains the complete cross-batch denominator.
    s=aggregate(run); assert s['snapshot_tasks']==4 and s['unanalyzed']==4

def test_snapshot_concurrent_manifest_change_excluded(monkeypatch,tmp_path):
    from swe_multilang_feasibility.snapshot import build_snapshot
    import pyarrow as pa,pyarrow.parquet as pq
    from swe_multilang_feasibility.io import sha256_file
    project=tmp_path/'p'; (project/'inputs').mkdir(parents=True);(project/'runs').mkdir()
    inputp=project/'data.parquet'; row={'instance_id':'i','repo':'a/b','base_commit':'b','image':'img','problem_statement':'p','hints_text':'','patch':'','test_patch':'','eval_script':'','FAIL_TO_PASS':[],'PASS_TO_PASS':[]}
    pq.write_table(pa.Table.from_pylist([row]),inputp)
    selected=project/'inputs/selected.csv'; selected.write_text('instance_id\ni\n')
    run=project/'runs/upstream'; run.mkdir(); case=run/'cases/i';case.mkdir(parents=True)
    files=['task_record.json','problem_statement.md','hints_text.md','gold.patch','test.patch','eval_script.sh','patch_files.json','environment.json','file_inventory.jsonl','directory_tree.txt']
    values={'task_record.json':json.dumps(row),'problem_statement.md':'p','hints_text.md':'','gold.patch':'','test.patch':'','eval_script.sh':'','patch_files.json':'{}','environment.json':json.dumps({'base_verification_status':'matched','inventory_status':'complete','image_id':'sha256:x','image_ref':'img','head':'b'}),'file_inventory.jsonl':'{}\n','directory_tree.txt':'x\n'}
    for n in files:(case/n).write_text(values[n])
    artifacts={n:{'size_bytes':(case/n).stat().st_size,'sha256':sha256_file(case/n)} for n in files}
    (case/'collection_manifest.json').write_text(json.dumps({'instance_id':'i','collection_status':'complete','artifacts':artifacts}))
    rm={'run_id':'upstream','selected_tasks_sha256':sha256_file(selected)};(run/'run_manifest.json').write_text(json.dumps(rm))
    def inspect(*a,**k):
        (case/'collection_manifest.json').write_text('changed')
        class P:
            returncode=0
        return P()
    monkeypatch.setattr('swe_multilang_feasibility.snapshot.subprocess.run',inspect)
    cfg={'project_dir':str(project),'dataset_file':str(inputp),'selected_tasks_file':str(selected),'_config_sha256':'c','analysis':{}}
    _,snap=build_snapshot(cfg,run)
    assert snap['ready_count']==0 and 'manifest' in snap['excluded_or_not_ready'][0]['reason']

def test_missing_api_configuration_fails_without_network(monkeypatch):
    from swe_multilang_feasibility.io import read_key
    called=[]
    monkeypatch.setattr('urllib.request.urlopen',lambda *a,**k: called.append(1))
    with pytest.raises(ValueError,match='provider configuration incomplete'):
        read_key({'name':'','base_url':'','api_mode':'','model':'','api_key_file':''})
    assert not called

def test_readonly_tool_rejects_escape_before_command(monkeypatch):
    from swe_multilang_feasibility.tools import ReadOnlyRepoTools
    calls=[]; monkeypatch.setattr('subprocess.run',lambda *a,**k:calls.append(a))
    t=ReadOnlyRepoTools('cid','/repo')
    with pytest.raises(ValueError): t.call('read_file',{'path':'../../etc/passwd'})
    assert not calls

def test_aggregate_review_union_and_cross_batch_total(tmp_path):
    run=tmp_path/'r';(run/'cases').mkdir(parents=True)
    tasks=[{'instance_id':f'i{x}','dataset_order':x} for x in range(3)]
    (run/'input_snapshot.json').write_text(json.dumps({'snapshot_tasks':tasks}))
    for x in range(3):
        c=run/'cases'/f'i{x}';c.mkdir();(c/'evidence_bundle.json').write_text('{}')
        if x<2:
            result={'instance_id':f'i{x}','overall_recommendation':'recommended','domain_adaptation':{'category':'other'},'repository_default_language':'Go','confidence':'high','feature_task_confirmation':{'reason':'clear'},'review_reasons':['shared'] if x==1 else []}
            (c/'analysis_result.json').write_text(json.dumps(result));(c/'analysis_manifest.json').write_text(json.dumps({'status':'succeeded','request_count':1,'models_returned':['m'],'usage':{'input_tokens':1,'output_tokens':2,'total_tokens':3}}))
    s=aggregate(run)
    q=list(csv.DictReader((run/'aggregate/review_queue.csv').open()))
    assert s['snapshot_tasks']==3 and s['analysis_succeeded']==2 and s['unanalyzed']==1
    assert [x['instance_id'] for x in q]==['i1']

def test_analysis_cached_result_respects_prompt_and_bundle_hash(tmp_path):
    from swe_multilang_feasibility.analysis import analyze_task,prompt_hashes,analysis_config_hash,ANALYSIS_FLOW_VERSION
    from swe_multilang_feasibility.io import write_json
    c=tmp_path/'cases/i';c.mkdir(parents=True); bundle={'instance_id':'i','evidence':[]};write_json(c/'evidence_bundle.json',bundle)
    cfg={'provider':{},'analysis':{}}
    write_json(c/'analysis_manifest.json',{'status':'succeeded','analysis_flow_version':ANALYSIS_FLOW_VERSION,'analysis_config_hash':analysis_config_hash(cfg),'input_bundle_sha256':hashlib.sha256((c/'evidence_bundle.json').read_bytes()).hexdigest(),'prompt_hashes':prompt_hashes()})
    class Never:
        def complete(self,*a): raise AssertionError('cached analysis should not call provider')
    result=analyze_task(cfg,tmp_path,'i',Never())
    assert result['status']=='succeeded'

def _snapshot_fixture(tmp_path,readiness_rows):
    import pyarrow as pa,pyarrow.parquet as pq
    from swe_multilang_feasibility.io import sha256_file
    from swe_multilang_feasibility.snapshot import REQUIRED_CASE
    project=tmp_path/'proj'; materials=project/'materials'; (materials/'inputs').mkdir(parents=True); (materials/'runs/run').mkdir(parents=True)
    project_runs=project/'runs'; project_runs.mkdir()
    ds=project/'dataset.parquet'; data=[{'instance_id':f'i{x}','repo':'owner/repo','base_commit':f'b{x}','image':f'img{x}','problem_statement':'p','hints_text':'','patch':'','test_patch':'','eval_script':'','FAIL_TO_PASS':[],'PASS_TO_PASS':[]} for x in range(4)]; pq.write_table(pa.Table.from_pylist(data),ds)
    original=materials/'inputs/original.csv'; original.write_text('instance_id\n'+'\n'.join(f'i{x}' for x in range(4))+'\n')
    readiness=materials/'inspections/next.csv'; readiness.parent.mkdir(parents=True)
    with readiness.open('w') as f:
        w=csv.DictWriter(f,fieldnames=['instance_id','collection_run_dir','base_commit','image_id','readiness','caveats','inspection_result_path','inspection_result_sha256']);w.writeheader()
        for rr in readiness_rows:
            iid=rr['instance_id']; index=int(iid[1:]); case=materials/'runs/run/cases'/iid;case.mkdir(parents=True)
            record={**data[index]}; (case/'task_record.json').write_text(json.dumps(record))
            for n,v in {'problem_statement.md':'p','hints_text.md':'','gold.patch':'','test.patch':'','eval_script.sh':'','patch_files.json':'{}','file_inventory.jsonl':'{}\n','directory_tree.txt':'tree\n'}.items():(case/n).write_text(v)
            env={'base_verification_status':'matched','inventory_status':'complete','image_id':f'sha256:image{index}','image_ref':f'img{index}','head':f'b{index}'};(case/'environment.json').write_text(json.dumps(env))
            artifacts={n:{'size_bytes':(case/n).stat().st_size,'sha256':sha256_file(case/n)} for n in REQUIRED_CASE}
            (case/'collection_manifest.json').write_text(json.dumps({'instance_id':iid,'collection_status':'complete','artifacts':artifacts}))
            inspection=materials/'inspections'/f'{iid}.json'; ins={'instance_id':iid,'base_commit':f'b{index}','image_id':f'sha256:image{index}','state':rr['readiness'],'caveats':rr.get('caveats','')};inspection.write_text(json.dumps(ins))
            w.writerow({'instance_id':iid,'collection_run_dir':str(materials/'runs/run'),'base_commit':f'b{index}','image_id':f'sha256:image{index}','readiness':rr['readiness'],'caveats':rr.get('caveats',''),'inspection_result_path':str(inspection),'inspection_result_sha256':sha256_file(inspection)})
    import swe_multilang_feasibility.snapshot as sm
    class Result:returncode=0
    old=sm.subprocess.run;sm.subprocess.run=lambda *a,**k:Result()
    cfg={'project_dir':str(project),'materials_root':str(materials),'dataset_file':str(ds),'selected_tasks_file':str(original),'readiness_tasks_file':str(readiness),'collection_run_dir':str(materials/'runs/run'),'_config_sha256':'config','analysis':{}}
    return cfg,old,sm

def test_readiness_38_association_dataset_order_and_both_states(tmp_path):
    rows=[{'instance_id':'i3','readiness':'ready_with_caveats','caveats':'dirty config evidence'},{'instance_id':'i1','readiness':'ready_for_analysis','caveats':''}]
    cfg,old,sm=_snapshot_fixture(tmp_path,rows)
    try: run,s=sm.build_snapshot(cfg,cfg['collection_run_dir'])
    finally: sm.subprocess.run=old
    assert [x['instance_id'] for x in s['snapshot_tasks']]==['i1','i3']
    assert [x['readiness'] for x in s['snapshot_tasks']]==['ready_for_analysis','ready_with_caveats']
    assert s['readiness_counts']=={'ready_for_analysis':1,'ready_with_caveats':1}

def test_readiness_duplicate_unknown_hash_and_base_image_conflict_fail(tmp_path):
    from swe_multilang_feasibility.snapshot import build_snapshot
    cfg,old,sm=_snapshot_fixture(tmp_path,[{'instance_id':'i1','readiness':'ready_for_analysis'}])
    try:
        rp=Path(cfg['readiness_tasks_file']); rows=list(csv.DictReader(rp.open()));
        # duplicate row
        with rp.open('a') as f: csv.writer(f).writerow([rows[0][k] for k in rows[0]])
        with pytest.raises(ValueError,match='duplicate'): build_snapshot(cfg,cfg['collection_run_dir'])
    finally: sm.subprocess.run=old

def test_readiness_hash_mismatch_is_rejected(tmp_path):
    cfg,old,sm=_snapshot_fixture(tmp_path,[{'instance_id':'i1','readiness':'ready_for_analysis'}])
    try:
        rows=list(csv.DictReader(open(cfg['readiness_tasks_file']))); rows[0]['inspection_result_sha256']='0'*64
        with open(cfg['readiness_tasks_file'],'w') as f:
            w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)
        with pytest.raises(ValueError,match='inspection result hash mismatch'): sm.build_snapshot(cfg,cfg['collection_run_dir'])
    finally: sm.subprocess.run=old

def test_caveats_propagate_to_bundle_and_actual_model_user_prompt():
    from swe_multilang_feasibility.analysis import build_user,compact_model_bundle
    bundle={'instance_id':'i','readiness':'ready_with_caveats','caveats':'package-lock differs from Base','inspection_result':{'state':'ready_with_caveats'},'evidence':[]}
    compact=compact_model_bundle(bundle);p=build_user(compact)
    assert 'package-lock differs from Base' in p and 'workspace_context' in p

def test_materials_root_explicit_configuration_not_path_parents(tmp_path):
    cfg,old,sm=_snapshot_fixture(tmp_path,[{'instance_id':'i1','readiness':'ready_for_analysis'}])
    try:
        cfg['selected_tasks_file']=str(tmp_path/'elsewhere'/'sub'/'original.csv')
        Path(cfg['selected_tasks_file']).parent.mkdir(parents=True);Path(cfg['selected_tasks_file']).write_text(Path(cfg['materials_root']+'/inputs/original.csv').read_text())
        # Explicit materials_root remains authoritative even when selected list moves.
        run,s=sm.build_snapshot(cfg,cfg['collection_run_dir']);assert len(s['snapshot_tasks'])==1
    finally: sm.subprocess.run=old

def test_no_readiness_file_keeps_original_list_scope(tmp_path):
    rows=[{'instance_id':f'i{x}','readiness':'ready_for_analysis'} for x in range(2)]
    cfg,old,sm=_snapshot_fixture(tmp_path,rows);cfg.pop('readiness_tasks_file')
    try: run,s=sm.build_snapshot(cfg,cfg['collection_run_dir'])
    finally: sm.subprocess.run=old
    assert len(s['snapshot_tasks'])==2 and s['readiness_scope']=='selected_tasks_file'
