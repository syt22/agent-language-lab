#!/usr/bin/env python3
"""Read explicit run directories without modifying their results."""
import argparse,csv,hashlib,json
from pathlib import Path

def canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'))
def test_counts(evaluation,group):
    tests=(evaluation.get('tests') or {}).get(group)
    if tests is None:return ''
    if not tests:return 'not_applicable'
    return canonical({state:sum(v==state for v in tests.values()) for state in sorted(set(tests.values()))})
def collect(runs):
    rows=[]; signatures={}
    for run in runs:
        run=Path(run).resolve()
        paths=sorted(run.glob('*/agent_result.json'))
        if not paths:raise ValueError('no agent_result.json in '+str(run))
        for path in paths:
            r=json.loads(path.read_text());cp=path.parent/'run_config.json'
            c=json.loads(cp.read_text()) if cp.exists() else {}
            e=r.get('evaluation') or {};recovered=path.parent/'evaluation/recovered_result.json'
            evaluation_source=path
            if not e and recovered.exists():e=json.loads(recovered.read_text());evaluation_source=recovered
            usage=r.get('usage') or {};specified=r.get('experiment_mode')=='specified_language'
            input_identity=run/'input_identity.json'
            signature={'fixed_inputs':json.loads(input_identity.read_text()) if input_identity.exists() else None,'test_patch_sha256':e.get('test_patch_sha256'),'eval_script_sha256':e.get('eval_script_sha256'),'provider':c.get('provider'),'limits':c.get('limits'),'agent':c.get('agent'),'image_id':r.get('image_id'),'base_commit':r.get('base_commit'),'experiment_mode':r.get('experiment_mode','ordinary_development'),'language_template_sha256':r.get('language_condition_template_sha256'),'prompt_version':r.get('prompt_version'),'framework':r.get('framework')}
            fingerprint=hashlib.sha256(canonical(signature).encode()).hexdigest() if c else ''
            row={'run_id':run.name,'instance_id':r['instance_id'],'experiment_mode':r.get('experiment_mode','ordinary_development'),'requested_implementation_language':r.get('requested_implementation_language') if specified else None,'model':r.get('configured_model'),'prompt_version':r.get('prompt_version'),'prompt_sha256':r.get('prompt_sha256'),'language_condition_template_version':r.get('language_condition_template_version'),'language_condition_template_sha256':r.get('language_condition_template_sha256'),'image_id':r.get('image_id'),'budget_config':canonical(c.get('limits')) if c else '', 'agent_status':r.get('status'),'evaluation_status':e.get('status'),'target_tests':test_counts(e,'FAIL_TO_PASS'),'regression_tests':test_counts(e,'PASS_TO_PASS'),'input_tokens':usage.get('input_tokens'),'output_tokens':usage.get('output_tokens'),'total_tokens':usage.get('total_tokens'),'usage_synthetic':usage.get('synthetic'),'request_count':r.get('request_count'),'format_error_count':r.get('format_error_count'),'api_retry_count':r.get('api_retry_count',r.get('retry_count')),'elapsed_seconds':r.get('elapsed_seconds'),'language_compliance_status':'not_reviewed','candidate_patch_path':r.get('candidate_patch_path'),'result_path':str(path),'evaluation_source':str(evaluation_source),'comparison_config_sha256':fingerprint}
            signatures.setdefault(r['instance_id'],[]).append(fingerprint);rows.append(row)
    for row in rows:
        values=signatures[row['instance_id']]
        row['same_task_config_consistent']='unknown' if not all(values) else ('yes' if len(set(values))==1 else 'no')
    return rows

def write_summary(rows,csv_path,md_path):
    csv_path=Path(csv_path);md_path=Path(md_path)
    if csv_path.resolve()==md_path.resolve() or csv_path.exists() or md_path.exists():raise FileExistsError('summary outputs must be new distinct files')
    for path in (csv_path,md_path):
        if 'runs' in path.resolve().parts:raise ValueError('write summaries outside source runs/')
    with csv_path.open('x',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    def cell(v):return str(v or '').replace('|','\\|').replace('\n',' ')
    lines=['# Language condition summary','','All language compliance is pending manual review. Ordinary historical runs are not language conditions. Unknown usage is blank; synthetic usage is labeled. Configuration comparison is within each task and excludes only requested language and its rendered prompt hash. It includes model/provider, budgets, image/Base, framework and prompt/template versions. Missing snapshots yield unknown.','','| Run | Task | Language | Stop | Evaluation | Tokens | Config consistent |','|---|---|---|---|---|---|---|']
    for r in rows:lines.append('| '+' | '.join(cell(r[k]) for k in ('run_id','instance_id','requested_implementation_language','agent_status','evaluation_status','total_tokens','same_task_config_consistent'))+' |')
    md_path.write_text('\n'.join(lines)+'\n')
def main():
    p=argparse.ArgumentParser();p.add_argument('--run-dir',action='append',required=True);p.add_argument('--csv',required=True);p.add_argument('--markdown',required=True);a=p.parse_args()
    runs=[Path(x).resolve() for x in a.run_dir]
    if len(set(runs))!=len(runs):raise ValueError('duplicate run directory')
    write_summary(collect(runs),a.csv,a.markdown)
if __name__=='__main__':main()
