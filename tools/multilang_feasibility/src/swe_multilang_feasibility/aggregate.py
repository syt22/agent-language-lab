import csv,json,hashlib
from collections import Counter
from pathlib import Path
from .io import load_json,write_json,sha256_file

def aggregate(run_dir):
    run=Path(run_dir); snap=load_json(run/'input_snapshot.json'); rows=[]; results=[]; failures=[]; models=set(); requests=retries=repairs=tools=0; itoks=otoks=ttoks=0; known_itoks=known_otoks=known_ttoks=False
    for entry in snap['snapshot_tasks']:
        iid=entry['instance_id']; case=run/'cases'/iid; mp=case/'analysis_manifest.json'
        if not mp.exists(): rows.append({'instance_id':iid,'state':'evidence_ready' if (case/'evidence_bundle.json').exists() else 'pending','overall_recommendation':'','domain':'','reason':''}); continue
        m=load_json(mp); requests+=m.get('request_count',0); retries+=m.get('retry_count',0); repairs+=m.get('repair_count',0); tools+=m.get('tool_call_count',0); models.update(m.get('models_returned',[]))
        u=m.get('usage') or {}
        if isinstance(u.get('input_tokens'),(int,float)): itoks+=u['input_tokens']; known_itoks=True
        if isinstance(u.get('output_tokens'),(int,float)): otoks+=u['output_tokens']; known_otoks=True
        if isinstance(u.get('total_tokens'),(int,float)): ttoks+=u['total_tokens']; known_ttoks=True
        resultp=case/'analysis_result.json'
        if m.get('status')=='succeeded' and resultp.exists():
            r=load_json(resultp); results.append(r); rows.append({'instance_id':iid,'state':'succeeded','overall_recommendation':r['overall_recommendation'],'domain':r['domain_adaptation']['category'],'reason':r['feature_task_confirmation']['reason']})
        else:
            failures.append({'instance_id':iid,'status':m.get('status'),'errors':m.get('errors',[])}); rows.append({'instance_id':iid,'state':m.get('status'),'overall_recommendation':'','domain':'','reason':'; '.join(m.get('errors',[]))})
    rec=[r for r in results if r['overall_recommendation']=='recommended']; cond=[r for r in results if r['overall_recommendation']=='conditionally_suitable']
    summary={'snapshot_tasks':len(snap['snapshot_tasks']),'evidence_ready':sum((run/'cases'/e['instance_id']/'evidence_bundle.json').exists() for e in snap['snapshot_tasks']),'analysis_succeeded':len(results),'analysis_failed':len(failures),'unanalyzed':len(snap['snapshot_tasks'])-len(results)-len(failures),'recommendation_counts':dict(Counter(r['overall_recommendation'] for r in results)),'domain_counts':dict(Counter(r['domain_adaptation']['category'] for r in results)),'recommended_candidates':len(rec),'conditionally_suitable':len(cond),'os_infrastructure_recommended':sum(r['domain_adaptation']['category']=='os_infrastructure' for r in rec),'total_model_requests':requests,'total_retries':retries,'total_repairs':repairs,'total_tool_calls':tools,'total_input_tokens':itoks if known_itoks else None,'total_output_tokens':otoks if known_otoks else None,'total_tokens':ttoks if known_ttoks else None,'models_returned':sorted(models)}
    out=run/'aggregate'; out.mkdir(exist_ok=True)
    def write_csv(name,data,fields):
        with (out/name).open('w',newline='',encoding='utf-8') as f: w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(data)
    write_csv('task_results.csv',rows,['instance_id','state','overall_recommendation','domain','reason'])
    write_csv('recommended_candidates.csv',[{'instance_id':r['instance_id'],'domain':r['domain_adaptation']['category'],'repository_default_language':r.get('repository_default_language'),'recommendation':r['overall_recommendation'],'confidence':r['confidence'],'reason':r['feature_task_confirmation']['reason']} for r in rec+cond],['instance_id','domain','repository_default_language','recommendation','confidence','reason'])
    review=[]
    for r in results:
        reasons=list(r.get('review_reasons',[]))
        if r.get('confidence')=='low' or r['overall_recommendation']=='insufficient_evidence': reasons.append('low_confidence_or_insufficient_evidence')
        if reasons: review.append({'instance_id':r['instance_id'],'reasons':'; '.join(dict.fromkeys(reasons))})
    write_csv('review_queue.csv',review,['instance_id','reasons'])
    (out/'task_results.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False,sort_keys=True)+'\n' for r in results))
    (out/'report.md').write_text('# Multilingual feasibility report\n\n'+json.dumps(summary,ensure_ascii=False,indent=2)+'\n\n## Recommended and conditional candidates\n\n'+'\n'.join(f"- {r['instance_id']}: {r['overall_recommendation']} ({r['domain_adaptation']['category']})" for r in rec+cond)+'\n\n## Scope\n\nThis is an evidence-based feasibility screen, not a validated multilingual implementation.\n')
    artifacts=[]
    for p in sorted(out.iterdir()):
        if p.is_file() and p.name!='artifact_manifest.json': artifacts.append({'path':p.name,'size_bytes':p.stat().st_size,'sha256':sha256_file(p)})
    write_json(out/'artifact_manifest.json',{'artifacts':artifacts})
    return summary
