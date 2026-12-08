import csv, json, hashlib
from collections import Counter
from pathlib import Path
import re
import yaml
from .dataset import read_dataset
from .persistence import write_json,write_text

CATEGORIES=['feature_addition','feature_extension','bug_fix','performance_or_refactor','test_build_documentation','unclear']
FUNCTIONAL_WORDING=re.compile(r'\b(?:add(?:ed|s|ing)?|support(?:ed|s|ing)?|introduc(?:e|ed|es|ing)|allow(?:ed|s|ing)?|enabl(?:e|ed|es|ing)|new\s+(?:option|api)|feature\s+request)\b',re.I)
NONFEATURE_CATEGORIES={'bug_fix','performance_or_refactor','test_build_documentation'}

def _feature_wording_signal(row):
    return bool(FUNCTIONAL_WORDING.search(str(row.get('problem_statement') or '')))

def _dataset_order(root, task_ids):
    """Return dataset order when the run snapshot identifies an available input."""
    config_path=root/'run_config.snapshot.yaml'
    if config_path.exists():
        try:
            cfg=yaml.safe_load(config_path.read_text()) or {}
            input_path=Path(cfg.get('input_file',''))
            if input_path.is_file():
                order={row['instance_id']:i for i,row in enumerate(read_dataset(input_path))}
                return sorted(task_ids,key=lambda iid:(order.get(iid,10**12),iid))
        except Exception:
            pass
    return sorted(task_ids)

def aggregate(run_dir,run_manifest):
    root=Path(run_dir); tasks=[]; failures=[]; models=set(); model_ids={}; review_signals=[]; task_records={}; duplicate_ids=[]
    for p in sorted((root/'tasks').glob('*/manifest.json')) if (root/'tasks').exists() else []:
        m=json.loads(p.read_text()); status=m.get('status'); iid=m.get('instance_id')
        if iid in task_records: duplicate_ids.append(iid)
        task_records[iid]={'manifest_path':p,'manifest':m,'status':status}
        reqmeta=p.parent/'request_metadata.json'; meta=json.loads(reqmeta.read_text()) if reqmeta.exists() else {}
        returned=m.get('model_returned') or meta.get('returned_model')
        if returned:
            models.add(returned); model_ids[iid]=returned
        parsed=p.parent/'parsed_result.json'
        if status=='succeeded' and parsed.exists():
            result=json.loads(parsed.read_text()); result['_single_task_result_path']=str(parsed.relative_to(root)); tasks.append(result)
            snap=p.parent/'input_snapshot.json'; row=json.loads(snap.read_text()) if snap.exists() else {}
            has_wording=_feature_wording_signal(row)
            if result.get('task_category') in NONFEATURE_CATEGORIES and has_wording:
                reason='problem_statement contains functional wording while model category is non-feature'
                review_signals.append({'instance_id':iid,'signal':'feature_wording_nonfeature_classification','task_category':result.get('task_category'),'review_reason':reason})
            if has_wording and result.get('confidence')=='low':
                review_signals.append({'instance_id':iid,'signal':'feature_wording_low_confidence','task_category':result.get('task_category'),'review_reason':'functional wording appears with low classification confidence'})
        elif status not in ('pending','running'):
            failures.append({'instance_id':m.get('instance_id'),'status':status,'error':m.get('error',''),'initial_validation_errors':meta.get('initial_validation_errors',m.get('initial_validation_errors',[])),'repair_validation_errors':meta.get('repair_validation_errors',m.get('repair_validation_errors',[]))})
    # A signal is a per-task/per-signal fact. Deduplicate repeated records while
    # retaining distinct automatic reasons for the same task.
    review_signals=list({(s.get('instance_id'),s.get('signal')):s for s in review_signals}.values())
    order=_dataset_order(root,task_records)
    task_order={iid:i for i,iid in enumerate(order)}
    tasks.sort(key=lambda x:(task_order.get(x.get('instance_id'),10**12),x.get('instance_id','')))
    total_tasks=len(task_records); succeeded=sum(v['status']=='succeeded' for v in task_records.values()); failed=total_tasks-succeeded
    cc=Counter(x.get('task_category') for x in tasks); conf=Counter(x.get('confidence') for x in tasks); ts=Counter(x.get('test_support') for x in tasks)
    category_total=sum(cc.get(k,0) for k in CATEGORIES)
    if len(duplicate_ids) or total_tasks!=succeeded+failed or category_total!=succeeded:
        raise ValueError(f'aggregate consistency failure: duplicate_instance_ids={sorted(set(duplicate_ids))}, total_tasks={total_tasks}, succeeded={succeeded}, failed={failed}, category_count={category_total}')
    modes=Counter(json.loads(p.read_text()).get('input_mode','single') for p in sorted((root/'tasks').glob('*/manifest.json')) if (root/'tasks').exists())
    requests=0; input_tokens=output_tokens=0
    for p in sorted((root/'tasks').glob('*/manifest.json')) if (root/'tasks').exists() else []:
        m=json.loads(p.read_text()); requests+=m.get('request_count',0)
        for usage_name in ('usage.json','repair_usage.json'):
            usage_path=p.parent/usage_name
            if usage_path.exists():
                u=json.loads(usage_path.read_text()); input_tokens+=u.get('input_tokens',u.get('prompt_tokens',0)) or 0; output_tokens+=u.get('output_tokens',u.get('completion_tokens',0)) or 0
                total=u.get('total_tokens')
                if isinstance(total,(int,float)): pass
    summary={'total_tasks':total_tasks,'succeeded':succeeded,'failed':failed,'feature_candidates':sum(x.get('is_feature_candidate') is True for x in tasks),'review_required':0,'category_counts':{k:cc.get(k,0) for k in CATEGORIES},'confidence_counts':dict(sorted(conf.items())),'test_support_counts':dict(sorted(ts.items())),'input_mode_counts':dict(sorted(modes.items())),'total_model_requests':requests,'total_input_tokens':input_tokens,'total_output_tokens':output_tokens,'total_tokens':input_tokens+output_tokens,'models_returned':sorted(models),'review_signal_counts':dict(sorted(Counter(s['signal'] for s in review_signals).items()))}
    out=root/'aggregate'; out.mkdir(parents=True,exist_ok=True)
    write_text(out/'failures.jsonl',''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in failures))
    final_run={**run_manifest,'models_returned':sorted(models)}
    write_text(out/'task_results.jsonl',''.join(json.dumps(x,ensure_ascii=False,sort_keys=True)+'\n' for x in tasks))
    fields=['instance_id','task_category','is_feature_candidate','confidence','test_support','review_required','reason']
    with open(out/'task_results.csv','w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows({k:t.get(k) for k in fields} for t in tasks)
    candidates=[x for x in tasks if x.get('is_feature_candidate') is True]
    review_rows=[{**x,'_review_reasons':list(x.get('review_reasons',[]))} for x in tasks if x.get('review_required')]
    review_by_id={x.get('instance_id'):x for x in review_rows}
    for signal in review_signals:
        if signal['instance_id'] in review_by_id:
            reasons=review_by_id[signal['instance_id']]['_review_reasons']
            if signal['signal'] not in reasons: reasons.append(signal['signal'])
        else:
            found=next((t for t in tasks if t.get('instance_id')==signal['instance_id']),{})
            review_by_id[signal['instance_id']]={**found,'_review_reasons':[signal['signal']]}
    reviews=list(review_by_id.values())
    summary['review_required']=len(review_by_id)
    with open(out/'review_queue.csv','w',newline='',encoding='utf-8') as f:
        fields2=['instance_id','task_category','confidence','test_support','review_required','review_reasons','reason']; w=csv.DictWriter(f,fieldnames=fields2); w.writeheader(); w.writerows({**{k:x.get(k) for k in fields2},'review_required':True,'review_reasons':'; '.join(dict.fromkeys(x.get('_review_reasons',[])))} for x in reviews)
    candidate_fields=['instance_id','repo','task_category','is_feature_candidate','confidence','test_support','review_required','summary','major_evidence','single_task_result_path']
    candidate_rows=[]
    result_by_id={x.get('instance_id'):x for x in tasks}
    for x in candidates:
        iid=x.get('instance_id'); canonical=result_by_id.get(iid,x); rec=task_records.get(iid,{}); snap=rec.get('manifest_path',Path()).parent/'input_snapshot.json'
        source=json.loads(snap.read_text()) if snap.exists() else {}
        evidence={k:canonical.get(k,[]) for k in ('requirement_evidence','implementation_evidence','test_evidence')}
        candidate_rows.append({'instance_id':iid,'repo':source.get('repo'),'task_category':canonical.get('task_category'),'is_feature_candidate':canonical.get('is_feature_candidate'),'confidence':canonical.get('confidence'),'test_support':canonical.get('test_support'),'review_required':iid in review_by_id,'summary':canonical.get('reason'),'major_evidence':json.dumps(evidence,ensure_ascii=False,sort_keys=True),'single_task_result_path':canonical.get('_single_task_result_path')})
    with open(out/'feature_candidates.csv','w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=candidate_fields); w.writeheader(); w.writerows(candidate_rows)
    write_text(out/'feature_candidates.jsonl',''.join(json.dumps(result_by_id.get(x.get('instance_id'),x),ensure_ascii=False,sort_keys=True)+'\n' for x in candidates))
    write_json(out/'final_results.json',{'run':final_run,'summary':summary,'tasks':tasks})
    write_json(out/'review_signals.json',review_signals)
    pct=lambda n: f'{100*n/len(tasks):.1f}%' if tasks else 'n/a'
    lines=['# Feature screening summary','',f"Run: {run_manifest.get('run_id','')}",f"Dataset SHA-256: {run_manifest.get('dataset_sha256','')}",'',f"Succeeded: {len(tasks)}; failed: {len(failures)}; planned: {summary['total_tasks']}",f"Feature candidates: {summary['feature_candidates']} ({pct(summary['feature_candidates'])})",'', '## Categories','']
    lines += [f'- {k}: {cc.get(k,0)} ({pct(cc.get(k,0))})' for k in CATEGORIES]
    lines += ['',f"Feature addition: {cc.get('feature_addition',0)}; feature extension: {cc.get('feature_extension',0)}",f"Test support: {dict(ts)}",f"Confidence: {dict(conf)}",f"Review required: {len(reviews)}",f"Review signals: {summary['review_signal_counts']}",f"Models returned: {summary['models_returned']}",f"Chunked tasks: {modes.get('chunked',0)}",f"Failures: {dict(Counter(x['status'] for x in failures))}",'','## Candidates','', '| Instance | Category | Confidence | Test support | Review |','|---|---|---|---|---|']
    review_ids={x.get('instance_id') for x in reviews}
    lines += [f"| {x.get('instance_id','')} | {x.get('task_category','')} | {x.get('confidence','')} | {x.get('test_support','')} | {x.get('instance_id') in review_ids} |" for x in candidates]
    lines += ['','Results are model-assisted screening signals, not final human labels. Chunked evidence and incomplete or mixed inputs may affect classification.']
    write_text(out/'summary.md','\n'.join(lines)+'\n')
    artifacts=[]
    for p in sorted(out.iterdir()):
        if p.is_file() and p.name!='artifact_manifest.json': artifacts.append({'path':p.name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'size_bytes':p.stat().st_size})
    write_json(out/'artifact_manifest.json',{'artifacts':artifacts})
    return summary
