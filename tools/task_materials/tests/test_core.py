import json
from pathlib import Path
import pytest
from swe_task_materials.core import select_tasks,parse_patch,path_within,safe_case_dir,inventory_and_tree,collect_one,aggregate_run,probe_docker,extract_task,collect_git,resolve_run_dir,run_batch,recover_case

def test_selection_order_dedup_and_exact_count(tmp_path):
    import pyarrow as pa, pyarrow.parquet as pq, csv
    dataset=tmp_path/'d.parquet'; pq.write_table(pa.Table.from_pylist([{'instance_id':f'i{i}','repo':'a/b','base_commit':'x','image':'a','patch':'','test_patch':'','problem_statement':'','hints_text':'','eval_script':''} for i in range(5)]),dataset)
    cand=tmp_path/'c.csv'; rev=tmp_path/'r.csv'
    cand.write_text('instance_id,task_category\ni3,feature_extension\ni1,feature_addition\n')
    rev.write_text('instance_id\ni3\n')
    m=select_tasks(dataset,cand,rev,tmp_path,expected_count=1)
    rows=list(csv.DictReader((tmp_path/'inputs/selected_tasks.csv').open()))
    assert m['selected_count']==1 and rows[0]['instance_id']=='i1'

def test_selection_duplicate_or_count_mismatch_stops(tmp_path):
    import pyarrow as pa, pyarrow.parquet as pq
    dataset=tmp_path/'d.parquet'; pq.write_table(pa.Table.from_pylist([{'instance_id':'i','repo':'a/b','base_commit':'x','image':'a','patch':'','test_patch':'','problem_statement':'','hints_text':'','eval_script':''}]),dataset)
    c=tmp_path/'c.csv'; r=tmp_path/'r.csv'; c.write_text('instance_id\ni\n'); r.write_text('instance_id\n')
    with pytest.raises(ValueError,match='differs from expected'): select_tasks(dataset,c,r,tmp_path,40)

def test_patch_new_delete_rename_special_paths_and_hunk_metadata():
    patch='''diff --git "a/path with space.txt" "b/path with space.txt"\nrename from path with space.txt\nrename to renamed file.txt\nsimilarity index 95%\ndiff --git a/new.txt b/new.txt\nnew file mode 100644\n--- /dev/null\n+++ b/new.txt\n@@ -0,0 +1,2 @@\n+one\n+two\n\\ No newline at end of file\ndiff --git a/deleted.txt b/deleted.txt\ndeleted file mode 100644\n--- a/deleted.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-gone\n'''
    out=parse_patch(patch,'patch')['files']
    assert out[0]['change_type']=='renamed' and out[0]['new_path']=='renamed file.txt'
    assert out[1]['change_type']=='added' and out[1]['added_lines']==2 and out[1]['hunks'][0]['no_newline_at_end']
    assert out[2]['change_type']=='deleted' and out[2]['deleted_lines']==1

def test_quoted_path_with_literal_quotes_and_unparseable_warning():
    result=parse_patch('diff --git "a/a\\\"b" "b/a\\\"b"\n--- "a/a\\\"b"\n+++ "b/a\\\"b"\n@@ nonsense\n','test_patch')
    assert result['files'][0]['old_path']=='a"b'
    assert result['files'][0]['warnings']

def test_paths_cannot_escape_output_or_follow_external_symlink(tmp_path):
    with pytest.raises(ValueError): safe_case_dir(tmp_path,'../escape')
    outside=tmp_path.parent/'outside'; outside.mkdir(exist_ok=True)
    (tmp_path/'link').symlink_to(outside,target_is_directory=True)
    assert not path_within(tmp_path,'link/secret')

def test_inventory_does_not_follow_symlinks_or_git_internals(tmp_path):
    import subprocess
    (tmp_path/'.git').mkdir(); (tmp_path/'a').mkdir(); (tmp_path/'a/f.txt').write_text('x')
    outside=tmp_path.parent/'elsewhere'; outside.mkdir(exist_ok=True); (outside/'secret').write_text('secret')
    (tmp_path/'escape').symlink_to(outside,target_is_directory=True)
    subprocess.run(['git','init','-q',str(tmp_path)],check=True); subprocess.run(['git','-C',str(tmp_path),'add','a/f.txt'],check=True)
    records,tree,limits=inventory_and_tree(tmp_path)
    paths={r['path'] for r in records}
    assert 'a/f.txt' in paths and not any(p.startswith('.git/') for p in paths)
    assert not any(p.startswith('escape/') for p in paths) and 'escape' in paths

def test_image_base_match_and_mismatch_are_reported_not_changed(monkeypatch,tmp_path):
    import subprocess
    class P:
        def __init__(self,stdout='',returncode=0): self.stdout=stdout; self.returncode=returncode; self.stderr=b'' if isinstance(stdout,bytes) else ''
    calls=[]
    def fake(args,**kwargs):
        calls.append(args)
        if args[1:3]==['image','inspect']:
            return P(json.dumps([{'Id':'sha256:img','RepoDigests':['repo@sha256:d'],'Os':'linux','Architecture':'amd64','Config':{}}]))
        if args[1]=='create': return P('cid\n')
        if args[1]=='start': return P()
        if args[1]=='exec' and '/bin/sh' in args: return P('/testbed/.git\n')
        if args[1]=='exec' and 'rev-parse' in args: return P('base\n')
        if args[1]=='exec' and 'status' in args: return P('')
        if args[1]=='exec' and 'ls-files' in args: return P(b'file.txt\0')
        if args[1]=='exec' and 'find' in args: return P(b'f\t1\tfile.txt\0')
        return P()
    monkeypatch.setattr(subprocess,'run',fake)
    same=probe_docker('img','owner/repo','base',tmp_path)
    mismatch=probe_docker('img','owner/repo','other',tmp_path)
    assert same['base_verification_status']=='matched' and same['file_count']==1
    assert mismatch['base_verification_status']=='mismatch'
    assert all('checkout' not in ' '.join(x) and 'reset' not in ' '.join(x) for x in calls)
    assert any(x[1]=='rm' for x in calls)

def test_image_failure_records_partial_and_never_collects_other_task(monkeypatch,tmp_path):
    import pyarrow as pa, pyarrow.parquet as pq, csv, subprocess
    rows=[{'instance_id':'i1','repo':'owner/repo','base_commit':'abc','image':'img','patch':'','test_patch':'','problem_statement':'p','hints_text':'','eval_script':''}]
    dataset=tmp_path/'d.parquet'; pq.write_table(pa.Table.from_pylist(rows),dataset)
    selected=tmp_path/'selected.csv'; selected.write_text('instance_id\ni1\n')
    run=tmp_path/'run'; case=run/'cases/i1'; case.mkdir(parents=True)
    (case/'task_record.json').write_text(json.dumps(rows[0])); (case/'patch_files.json').write_text('{}')
    def fake(args,**kwargs): return subprocess.CompletedProcess(args,1,'','image missing')
    monkeypatch.setattr(subprocess,'run',fake)
    result=collect_one(dataset,selected,run,'i1','image',True,1,tmp_path/'cache')
    assert result['environment_status']=='image_pull_failed'
    env=json.loads((case/'environment.json').read_text()); assert env['source_status']=='unavailable'

def test_collection_aggregate_tracks_source_and_environment_separately(tmp_path):
    case=tmp_path/'cases/i'; case.mkdir(parents=True)
    (case/'collection_manifest.json').write_text(json.dumps({'instance_id':'i','status':'materials_extracted','patch_warnings':{'implementation':{'warnings':[]},'tests':{'warnings':[]}}}))
    (case/'environment.json').write_text(json.dumps({'source_status':'available','base_verification_status':'mismatch','environment_status':'image_inspected'}))
    rows=aggregate_run(tmp_path)
    assert rows[0]['source_status']=='available' and rows[0]['base_verification_status']=='mismatch' and rows[0]['environment_status']=='image_inspected'

def test_extraction_cache_reuses_identical_files_and_refuses_changed_input(tmp_path):
    row={'instance_id':'cache','problem_statement':'p','hints_text':'','patch':'','test_patch':'','eval_script':'','other':1}
    extract_task(row,tmp_path)
    first=(tmp_path/'task_record.json').read_bytes()
    extract_task(row,tmp_path)
    assert (tmp_path/'task_record.json').read_bytes()==first
    with pytest.raises(FileExistsError): extract_task({**row,'problem_statement':'changed'},tmp_path)

def test_git_network_failure_is_recorded_without_checkout(monkeypatch,tmp_path):
    import subprocess
    calls=[]
    def fake(args,**kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args,128,'','network unavailable')
    monkeypatch.setattr(subprocess,'run',fake)
    result=collect_git('owner/repo','deadbeef',tmp_path,timeout=1)
    assert result['source_status']=='unavailable' and result['environment_status']=='git_clone_failed'
    assert len(calls)==1 and 'checkout' not in calls[0]

def seed_run(root,name='run-a',selected='selection'):
    import hashlib
    (root/'inputs').mkdir(exist_ok=True)
    selected_path=root/'inputs/selected_tasks.csv'; selected_path.write_text('instance_id\na\n')
    run=root/'runs'/name; run.mkdir(parents=True)
    (root/'inputs').mkdir(exist_ok=True); selection=root/'inputs/selection_manifest.json'; selection.write_text(json.dumps({'id':'selection','selected_tasks_sha256':hashlib.sha256(selected_path.read_bytes()).hexdigest()}))
    m={'run_id':name,'selection_manifest_sha256':hashlib.sha256(selection.read_bytes()).hexdigest(),'selected_tasks_sha256':hashlib.sha256(selected_path.read_bytes()).hexdigest(),'config_sha256':'cfg'}
    (run/'run_manifest.json').write_text(json.dumps(m))
    return run

def test_run_selection_ignores_batch_log_dirs_and_requires_explicit_multiple(tmp_path):
    good=seed_run(tmp_path)
    bad=tmp_path/'runs/batch_logs_20261130T0000'; bad.mkdir()
    (bad/'results.jsonl').write_text('{}')
    assert resolve_run_dir(tmp_path)==good
    seed_run(tmp_path,'run-b')
    with pytest.raises(ValueError,match='multiple valid run directories'):
        resolve_run_dir(tmp_path)

def test_explicit_run_directory_is_used_and_validated(tmp_path):
    good=seed_run(tmp_path)
    assert resolve_run_dir(tmp_path,good)==good
    outside=tmp_path/'elsewhere'; outside.mkdir()
    with pytest.raises(ValueError,match='child of configured'):
        resolve_run_dir(tmp_path,outside)

def test_recovery_transfers_valid_outputs_and_preserves_source(tmp_path):
    row={'instance_id':'i','base_commit':'base','image':'img'}
    formal=tmp_path/'formal/i'; formal.mkdir(parents=True)
    for n,v in {'task_record.json':json.dumps(row),'problem_statement.md':'p','hints_text.md':'h','gold.patch':'g','test.patch':'t','eval_script.sh':'e','patch_files.json':'{}'}.items(): (formal/n).write_text(v)
    import hashlib
    arts={n:{'size_bytes':(formal/n).stat().st_size,'sha256':hashlib.sha256((formal/n).read_bytes()).hexdigest()} for n in ['task_record.json','problem_statement.md','hints_text.md','gold.patch','test.patch','eval_script.sh','patch_files.json']}
    (formal/'collection_manifest.json').write_text(json.dumps({'instance_id':'i','artifacts':arts}))
    src=tmp_path/'misplaced/i'; src.mkdir(parents=True)
    env={'image_ref':'img','head':'base','base_verification_status':'matched','source_status':'available','inventory_status':'complete','collection_status':'complete'}
    (src/'environment.json').write_text(json.dumps(env)); (src/'file_inventory.jsonl').write_text('{}\n'); (src/'directory_tree.txt').write_text('repo/\n')
    sm={'instance_id':'i','collection_status':'complete','artifacts':{}}
    for n in ['environment.json','file_inventory.jsonl','directory_tree.txt']:
        p=src/n; sm['artifacts'][n]={'size_bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
    (src/'collection_manifest.json').write_text(json.dumps(sm))
    row['_formal_case']=str(formal)
    ops=[]; log=recover_case(src,formal,row,tmp_path/'backup',ops)
    assert log['status']=='recovered_complete' and (formal/'file_inventory.jsonl').exists()
    assert (src/'environment.json').exists() and json.loads((formal/'task_record.json').read_text())=={'instance_id':'i','base_commit':'base','image':'img'}
    assert json.loads((formal/'collection_manifest.json').read_text())['collection_status']=='complete'

def test_recovery_conflict_does_not_overwrite_destination(tmp_path):
    formal=tmp_path/'formal/i'; src=tmp_path/'bad/i'; formal.mkdir(parents=True); src.mkdir(parents=True)
    for d in (formal,src):
        row={'instance_id':'i','base_commit':'base','image':'img'}
        for n,v in {'task_record.json':json.dumps(row),'problem_statement.md':'p','hints_text.md':'h','gold.patch':'g','test.patch':'t','eval_script.sh':'e','patch_files.json':'{}'}.items(): (d/n).write_text(v)
        env={'image_ref':'img','head':'base','base_verification_status':'matched','source_status':'available','inventory_status':'complete'}; (d/'environment.json').write_text(json.dumps(env)); (d/'file_inventory.jsonl').write_text('{}\n'); (d/'directory_tree.txt').write_text('tree\n')
        import hashlib
        artifacts={p.name:{'size_bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in d.iterdir() if p.name!='collection_manifest.json'}
        (d/'collection_manifest.json').write_text(json.dumps({'instance_id':'i','collection_status':'complete','artifacts':artifacts}))
    (formal/'environment.json').write_text('different destination')
    row=json.loads((formal/'task_record.json').read_text()); row['_formal_case']=str(formal)
    result=recover_case(src,formal,row,tmp_path/'backup',[])
    assert result['status']=='conflict' and (formal/'environment.json').read_text()=='different destination'

def test_batch_continues_after_timeout_and_skips_completed(tmp_path):
    import hashlib
    import pyarrow as pa, pyarrow.parquet as pq
    project=tmp_path; run=seed_run(project)
    selected=project/'inputs/selected_tasks.csv'; selected.write_text('instance_id\na\nb\n')
    # Update run list provenance to this two-task fixture.
    manifest=json.loads((run/'run_manifest.json').read_text()); manifest['selected_tasks_sha256']=hashlib.sha256(selected.read_bytes()).hexdigest(); (run/'run_manifest.json').write_text(json.dumps(manifest))
    selection=project/'inputs/selection_manifest.json'; sm=json.loads(selection.read_text()); sm['selected_tasks_sha256']=hashlib.sha256(selected.read_bytes()).hexdigest(); selection.write_text(json.dumps(sm)); manifest['selection_manifest_sha256']=hashlib.sha256(selection.read_bytes()).hexdigest(); (run/'run_manifest.json').write_text(json.dumps(manifest))
    dataset=project/'data.parquet'; pq.write_table(pa.Table.from_pylist([{'instance_id':'a','base_commit':'a','image':'img'},{'instance_id':'b','base_commit':'b','image':'img'}]),dataset)
    # Valid complete record for a, so it is reused.
    case=run/'cases/a'; case.mkdir(parents=True)
    record={'instance_id':'a','base_commit':'a','image':'img'}; (case/'task_record.json').write_text(json.dumps(record))
    env={'image_ref':'img','head':'a','base_verification_status':'matched','source_status':'available','inventory_status':'complete'}; (case/'environment.json').write_text(json.dumps(env))
    for n,v in {'problem_statement.md':'p','hints_text.md':'h','gold.patch':'g','test.patch':'t','eval_script.sh':'e','patch_files.json':'{}','file_inventory.jsonl':'{}\n','directory_tree.txt':'tree\n'}.items(): (case/n).write_text(v)
    import hashlib
    artifact_names=('task_record.json','environment.json','problem_statement.md','hints_text.md','gold.patch','test.patch','eval_script.sh','patch_files.json','file_inventory.jsonl','directory_tree.txt')
    artifacts={n:{'size_bytes':(case/n).stat().st_size,'sha256':hashlib.sha256((case/n).read_bytes()).hexdigest()} for n in artifact_names}
    (case/'collection_manifest.json').write_text(json.dumps({'instance_id':'a','collection_status':'complete','artifacts':artifacts}))
    calls=[]
    def executor(iid,log):
        calls.append(iid)
        if iid=='b': raise TimeoutError('download took too long')
    result=run_batch(project,run,selected,dataset,executor,log_dir=project/'logs')
    assert calls==['b'] and result['results'][0]['status']=='skipped_completed'
    assert result['results'][1]['status']=='failed' and result['results'][1]['error_type']=='TimeoutError'
    assert list((project/'logs').glob('*-results.json'))

def test_collection_complete_requires_nonempty_inventory_and_tree(tmp_path):
    from swe_task_materials.core import _case_payload_valid
    case=tmp_path/'cases/i'; case.mkdir(parents=True)
    row={'instance_id':'i','base_commit':'base','image':'img','_formal_case':str(case)}
    for n,v in {'task_record.json':json.dumps(row),'problem_statement.md':'p','hints_text.md':'h','gold.patch':'g','test.patch':'t','eval_script.sh':'e','patch_files.json':'{}','environment.json':json.dumps({'image_ref':'img','head':'base','base_verification_status':'matched','inventory_status':'complete'}),'file_inventory.jsonl':'','directory_tree.txt':''}.items(): (case/n).write_text(v)
    import hashlib
    names=('task_record.json','problem_statement.md','hints_text.md','gold.patch','test.patch','eval_script.sh','patch_files.json','environment.json','file_inventory.jsonl','directory_tree.txt')
    artifacts={n:{'size_bytes':(case/n).stat().st_size,'sha256':hashlib.sha256((case/n).read_bytes()).hexdigest()} for n in names}
    (case/'collection_manifest.json').write_text(json.dumps({'instance_id':'i','collection_status':'complete','artifacts':artifacts}))
    ok,reason=_case_payload_valid(case,row)
    assert not ok and 'empty' in reason
