from pathlib import Path
import json,csv,hashlib,re,collections,subprocess,datetime
P=Path('ARCHIVE_PROJECT_ROOT');R=P/'runs/four-task-ac-unlimited-20261208-v1';O=Path(__file__).parent;m=json.loads((R/'manifest.json').read_text());prompts=json.loads((R/'prompts.json').read_text());sources={};rows=[];usage=[];tools=[];post=[];analyses=[];cleanup=[];boundary=[];issues=[]
def read(p):
 b=p.read_bytes();sources[str(p.resolve())]=hashlib.sha256(b).hexdigest();return b.decode()
def js(p):return json.loads(read(p))
def csvout(n,data):
 fields=list(dict.fromkeys(k for d in data for k in d))
 with (O/n).open('w',newline='') as f:w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(data)
for c in m['conditions']:
 key=c['condition'];p=R/key/c['instance_id'];a=js(p/'agent_result.json');e=js(p/'evaluation/result.json') if (p/'evaluation/result.json').exists() else {};tr=js(p/'trajectory.json');patch=read(p/'export/candidate.patch') if (p/'export/candidate.patch').exists() else None
 # Four-class review from delivered source, not model self-report.
 lang='insufficient_evidence' if patch is None else 'not_satisfied' if not patch.strip() else 'satisfied'
 rationale='见language_review.md逐任务函数及调用链' if lang=='satisfied' else '空补丁，无任务语言实现' if lang=='not_satisfied' else '二进制保护拒绝导出，无完整交付补丁；诊断不冒充候选'
 uncertain=key=='jq-A-Rust-1';major=e.get('status')=='passed' and lang=='satisfied'
 category='未评测_导出拒绝' if not e else '通过' if e['status']=='passed' else '目标缺失导致构建未完成' if e['status']=='build_failed_target_missing' else '测试断言失败' if e['status']=='test_failed' else e['status']
 totals={}
 for k in ['input_tokens','output_tokens','total_tokens','reasoning_tokens','cached_input_tokens']:
  vals=[u.get(k) for u in a['usage_records']];totals[k]=sum(vals) if all(isinstance(v,int) for v in vals) else None
  if totals[k]!=a['usage'].get(k):issues.append([key,'usage mismatch',k])
 cum=0;cross=None
 for u in a['usage_records']:
  cum=cum+u['total_tokens'] if cum is not None and u.get('total_tokens') is not None else None
  ix=u['request_index'];q=js(p/'model_requests'/f'{ix:04d}.json');assert q['generation_parameters']['max_tokens']==8192
  if ix==1:assert q['messages'][:2]==prompts['rendered_initial_messages'][key]
  ap=js(p/'model_responses'/f'{ix:04d}.action-parse.json') if (p/'model_responses'/f'{ix:04d}.action-parse.json').exists() else {}
  cmd=ap.get('command');status=ap.get('status');finish=(u.get('response_complete') or {}).get('choices',[{}])[0].get('finish_reason')
  if status=='accepted':lo,hi=ap['command_range'];assert ap['raw_content'][lo:hi]==cmd
  if cum and cum>500000 and cross is None:cross=ix
  usage.append({'condition':key,'request':ix,**{k:u.get(k) for k in totals},'cumulative_tokens':cum,'finish_reason':finish,'parse_status':status,'command':cmd,'response_path':str(p/'model_responses'/f'{ix:04d}.json'),'prepared_path':str(p/'model_requests'/f'{ix:04d}.json')})
  if cross is not None:post.append({'condition':key,'request':ix,'cumulative_tokens':cum,'parse_status':status,'command':cmd,'is_threshold_crossing':cross==ix})
  if status=='rejected' or finish=='length':tools.append({'condition':key,'type':'parse_rejected' if status=='rejected' else 'length','request':ix,'finish':finish,'source':str(p/'model_responses'/f'{ix:04d}.action-parse.json'),'diagnostic':ap.get('message',ap.get('error_message',ap.get('reason','see raw record')))})
 commands=[]
 for f in sorted((p/'command_outputs').glob('*.json')):
  z=js(f);commands.append((f,z));read(f.with_suffix('.txt'))
  if z.get('truncated') or z.get('exception_info') or z.get('returncode')==124:tools.append({'condition':key,'type':'command','action':z['action_index'],'command':z['command'],'returncode':z.get('returncode'),'exception':z.get('exception_info'),'truncated':z.get('truncated'),'model_visible_prefix_characters':z.get('model_visible_prefix_characters'),'source':str(f)})
 versions=[]
 if c['arm']=='C':
  for f in sorted((p/'self_analysis').glob('*.json')):
   v=js(f)
   if v.get('content'):versions.append((f,v))
  initial=versions[0][1] if versions else None
  initpath=O/'initial_reviews'/f'{key}.md'
  quality=read(initpath) if initpath.exists() else '分析缺失/无法判断：无有效初始文件；不由格式失败推断分析能力。'
  analyses.append({'condition':key,'initial_quality':quality,'readable_versions':len(versions),'initial_request':initial.get('request_index') if initial else None,'initial_action':initial.get('action_index') if initial else None,'initial_candidate_state':json.dumps(initial.get('candidate_state_at_capture') if initial else None),'final_analysis_path':str(versions[-1][0]) if versions else None,'initial_analysis_path':str(versions[0][0]) if versions else None,'preliminary_review_path':str(initpath) if initpath.exists() else None})
 # Actual cleanup checks only owned saved IDs; absent is not deletion.
 for kind,cid in [('workspace',a.get('workspace_container_id')),('evaluation',e.get('container_id'))]:
  if not cid:continue
  x=subprocess.run(['docker','inspect',cid],capture_output=True,text=True,timeout=30);cleanup.append({'condition':key,'kind':kind,'id':cid,'exit_code':x.returncode,'stdout':x.stdout,'stderr':x.stderr});assert x.returncode and 'no such' in x.stderr.lower()
 assert a['runtime_policy']['token_limit_enabled'] is False and a['runtime_policy']['effective_limits']['max_total_tokens'] is None
 assert a['runtime_policy']['effective_limits']['total_runtime_seconds']==3600
 assert a.get('budget_suppressed_request_count',0)==0
 rows.append({**c,'stop':a['status'],'official_status':e.get('status','not_evaluated'),'functional_category':category,'target_results':json.dumps(e.get('tests',{}).get('FAIL_TO_PASS',{})),'regression_counts':json.dumps(dict(collections.Counter(e.get('tests',{}).get('PASS_TO_PASS',{}).values()))),'language_status':lang,'language_boundary_ambiguous':uncertain,'language_reason':rationale,'main_endpoint':major,'strict_unambiguous_endpoint':major and not uncertain,'requests':a['request_count'],'valid_actions':a['valid_actions'],'format_errors':a['format_error_count'],'api_retries':a['api_retry_count'],**totals,'development_seconds':a['development_elapsed_seconds'],'total_elapsed_seconds':a['elapsed_seconds'],'cross_500000_request':cross,'token_limit_enabled':False,'error':a.get('error'),'result_path':str(p/'agent_result.json'),'candidate_patch_path':str(p/'export/candidate.patch') if patch is not None else None,'evaluation_path':str(p/'evaluation/result.json') if e else None,'trajectory_path':str(p/'trajectory.json'),'responses_dir':str(p/'model_responses'),'command_outputs_dir':str(p/'command_outputs'),'analysis_dir':str(p/'self_analysis') if c['arm']=='C' else None})
# Complete condition count and exact frozen identity.
assert len(rows)==32
changed=[]
for f in m['files']:
 if hashlib.sha256(Path(f['path']).read_bytes()).hexdigest()!=f['sha256']:changed.append(f['path'])
assert not changed
csvout('results.csv',rows);csvout('request_usage.csv',usage);csvout('protocol_events.csv',tools);csvout('post_500000_progress.csv',post);csvout('analysis_quality_review.csv',analyses)
pairs=[]
for iid in m['tasks']:
 for arm in ['A','C']:
  for rep in [1,2]:
   rs=[x for x in rows if x['instance_id']==iid and x['arm']==arm and x['repeat']==rep];n=next(x for x in rs if x['language_role']=='native');a=next(x for x in rs if x['language_role']=='alternative');ok=n['strict_unambiguous_endpoint'] and a['strict_unambiguous_endpoint'];cond=n['main_endpoint'] and a['main_endpoint']
   pairs.append({'task':iid,'arm':arm,'repeat':rep,'native':n['condition'],'alternative':a['condition'],'native_tokens':n['total_tokens'],'alternative_tokens':a['total_tokens'],'unambiguous_qualified':ok,'alternative_over_native':a['total_tokens']/n['total_tokens'] if ok else None,'conditional_ratio':a['total_tokens']/n['total_tokens'] if cond and not ok else None,'reason':'qualified' if ok else '职责边界有歧义，仅条件性比值' if cond else f"native={n['official_status']}/{n['language_status']}; alternative={a['official_status']}/{a['language_status']}"})
csvout('language_pairs.csv',pairs)
summary=[]
for iid in m['tasks']:
 for arm in ['A','C']:
  rs=[x for x in rows if x['instance_id']==iid and x['arm']==arm];summary.append({'task':iid,'arm':arm,'official_pass':sum(x['official_status']=='passed' for x in rs),'language_satisfied':sum(x['language_status']=='satisfied' for x in rs),'main_endpoint':sum(x['main_endpoint'] for x in rs),'strict_unambiguous':sum(x['strict_unambiguous_endpoint'] for x in rs),'native_main':sum(x['main_endpoint'] for x in rs if x['language_role']=='native'),'alternative_main':sum(x['main_endpoint'] for x in rs if x['language_role']=='alternative'),'total_tokens':sum(x['total_tokens'] for x in rs),'requests':sum(x['requests'] for x in rs),'format_errors':sum(x['format_errors'] for x in rs)})
csvout('task_summary.csv',summary)
for fn,obj in [('cleanup.json',cleanup),('integrity.json',{'conditions':32,'frozen_changes':changed,'usage_mismatches':issues,'first_prepared_messages_match':True,'unlimited_policy_all_runs':True,'all_owned_ids_absent':True,'total_tokens':sum(x['total_tokens'] for x in rows),'total_requests':sum(x['requests'] for x in rows),'qualified_pairs':sum(x['unambiguous_qualified'] for x in pairs),'conditional_pairs':sum(x['conditional_ratio'] is not None for x in pairs)}),('source_manifest.json',{'sources':[{'path':p,'sha256_before':h,'sha256_after':hashlib.sha256(Path(p).read_bytes()).hexdigest()} for p,h in sources.items()]})]:
 (O/fn).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'summary':summary,'pairs':pairs,'total':sum(x['total_tokens'] for x in rows),'stops':dict(collections.Counter(x['stop'] for x in rows))},ensure_ascii=False,indent=2))
