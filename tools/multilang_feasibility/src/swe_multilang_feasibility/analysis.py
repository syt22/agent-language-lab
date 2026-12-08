import hashlib,json,re,time
from pathlib import Path
from .io import load_json,write_json,sha256_file,read_key
from .provider import OpenAICompatible,retry_call
from .evidence import _start_container,_locate_repo
from .tools import ReadOnlyRepoTools

ROOT=Path(__file__).resolve().parent/'resources'
SCHEMA_PATH=ROOT/'schemas/analysis_result.schema.json'
SCHEMA=json.loads(SCHEMA_PATH.read_text())

def validate(result,iid,bundle):
    errors=[]
    def check(x,s,path='$'):
        if 'type' in s:
            typ=s['type']; types=typ if isinstance(typ,list) else [typ]
            good=any({'object':isinstance(x,dict),'array':isinstance(x,list),'string':isinstance(x,str),'boolean':type(x)is bool,'null':x is None}.get(t,True) for t in types)
            if not good: errors.append(path+': wrong type'); return
        if 'enum' in s and x not in s['enum']: errors.append(path+': invalid enum')
        if isinstance(x,dict):
            for k in s.get('required',[]):
                if k not in x: errors.append(path+'.'+k+': required')
            for k,v in x.items():
                if k in s.get('properties',{}): check(v,s['properties'][k],path+'.'+k)
                elif s.get('additionalProperties') is False: errors.append(path+'.'+k+': unexpected property')
        if isinstance(x,list) and 'items' in s:
            for i,v in enumerate(x): check(v,s['items'],f'{path}[{i}]')
    check(result,SCHEMA)
    if isinstance(result,dict):
        if result.get('instance_id')!=iid: errors.append('instance_id mismatch')
        allowed={e['evidence_id'] for e in bundle.get('evidence',[])}
        for ref in result.get('evidence_references',[]):
            if ref not in allowed: errors.append(f'unknown evidence reference: {ref}')
        for plan in result.get('language_plans',[]):
            for ref in plan.get('evidence_refs',[]):
                if ref not in allowed: errors.append(f'unknown evidence reference: {ref}')
        if result.get('overall_recommendation')=='recommended':
            langs={p.get('language','').lower() for p in result.get('language_plans',[]) if p.get('substantive_implementation_role')}
            if len(langs)<2: errors.append('recommended requires at least two substantive language plans')
    return errors

def extract_json(text):
    try: return json.loads(text)
    except json.JSONDecodeError:
        a=text.find('{'); b=text.rfind('}')
        if a<0 or b<=a: raise ValueError('no JSON object in response')
        return json.loads(text[a:b+1])

def build_user(bundle):
    template=(ROOT/'prompts/feasibility_user.md').read_text(); vals={'{{INSTANCE_ID}}':bundle['instance_id'],'{{SCHEMA}}':json.dumps(SCHEMA,ensure_ascii=False,indent=2),'{{EVIDENCE}}':json.dumps(bundle,ensure_ascii=False)}
    for token,value in vals.items():
        if token not in template: raise ValueError('prompt template missing '+token)
        template=template.replace(token,value)
    if any(token in template for token in vals): raise ValueError('unresolved prompt template token')
    template += '\n\nWorkspace readiness/caveats are provided once in workspace_context within the evidence bundle. Treat them as environment evidence, separate from Base source.'
    return template

def _usage_sum(items):
    out={'input_tokens':None,'output_tokens':None,'total_tokens':None}; known=[x.get('usage') for x in items if isinstance(x.get('usage'),dict)]
    if not known: return out
    for key,alt in [('input_tokens','prompt_tokens'),('output_tokens','completion_tokens')]:
        vals=[u.get(key,u.get(alt)) for u in known]
        out[key]=sum(v for v in vals if isinstance(v,(int,float))) if any(isinstance(v,(int,float)) for v in vals) else None
    totals=[u.get('total_tokens') for u in known]
    out['total_tokens']=sum(v for v in totals if isinstance(v,(int,float))) if any(isinstance(v,(int,float)) for v in totals) else None
    return out

TOOL_DEFS=[{'type':'function','name':'list_directory','description':'List one repository directory, nonrecursive.','parameters':{'type':'object','properties':{'path':{'type':'string'}},'required':['path'],'additionalProperties':False}}, {'type':'function','name':'read_file','description':'Read a bounded range from a repository file.','parameters':{'type':'object','properties':{'path':{'type':'string'},'start_line':{'type':'integer'},'max_lines':{'type':'integer'}},'required':['path'],'additionalProperties':False}}, {'type':'function','name':'search_text','description':'Search fixed text in repository files.','parameters':{'type':'object','properties':{'path':{'type':'string'},'query':{'type':'string'}},'required':['path','query'],'additionalProperties':False}}, {'type':'function','name':'file_metadata','description':'Read metadata for one repository path.','parameters':{'type':'object','properties':{'path':{'type':'string'}},'required':['path'],'additionalProperties':False}}]

ANALYSIS_FLOW_VERSION='0.2.0-tools-inputview'

def compact_model_bundle(bundle):
    """Compact repetitive inventories; keep the complete evidence bundle locally."""
    evidence=[e for e in bundle.get('evidence',[]) if e.get('evidence_id','').startswith(('req.','patch.','tests.','src.','config.'))]
    tree=bundle.get('directory_tree') or {}; paths=tree.get('paths',[]); lang=bundle.get('language_inventory') or {}; omissions=list(bundle.get('omissions',[]))
    omitted=max(0,len(paths)-120)
    if omitted: omissions.append({'section':'directory_tree','omitted_entries':omitted,'reason':'compact view; use list_directory for relevant modules'})
    unknown=lang.get('unrecognized_paths',[]); unknown_omitted=max(0,len(unknown)-80)
    if unknown_omitted: omissions.append({'section':'language_inventory.unrecognized_paths','omitted_entries':unknown_omitted,'reason':'summary only; use read-only tools'})
    compact_lang={k:v for k,v in lang.items() if k!='unrecognized_paths'}; compact_lang['unrecognized_paths_sample']=unknown[:80]
    return {'input_view_version':ANALYSIS_FLOW_VERSION,'instance_id':bundle.get('instance_id'),'dataset_order':bundle.get('dataset_order'),'base_commit':bundle.get('base_commit'),'head':bundle.get('head'),'image_id':bundle.get('image_id'),'repository_path_in_container':bundle.get('repository_path_in_container'),'source_run_dir':bundle.get('source_run_dir'),'workspace_differences':bundle.get('workspace_differences'),'workspace_context':{'readiness':bundle.get('readiness'),'caveats':bundle.get('caveats',''),'inspection_result':bundle.get('inspection_result'),'inspection_result_path':bundle.get('inspection_result_path'),'inspection_result_sha256':bundle.get('inspection_result_sha256')},'language_inventory':compact_lang,'toolchain_versions':bundle.get('toolchain_versions'),'directory_tree':{'paths':paths[:120],'total_entries':len(paths),'omitted_entries':omitted,'note':'Use list_directory/read_file/search_text/file_metadata for additional relevant evidence.'},'cross_language_search':bundle.get('cross_language_search'),'evidence':evidence,'omissions':omissions,'complete_evidence_available_locally':True}

def analysis_config_hash(cfg):
    p=cfg.get('provider',{}); safe={k:v for k,v in p.items() if k not in ('api_key','key','api_key_file')}; safe['api_key_file_configured']=bool(p.get('api_key_file'))
    material={'provider':safe,'analysis':cfg.get('analysis',{}),'schema_sha256':sha256_file(SCHEMA_PATH),'tools':TOOL_DEFS,'input_view_version':ANALYSIS_FLOW_VERSION}
    return hashlib.sha256(json.dumps(material,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def prompt_material(sys,user):
    return [{'role':'system','content':sys},{'role':'user','content':user}]

def serialized_request(sys,user,tools,mode,model='configured-model',history=None,max_output_tokens=3500):
    from .provider import format_tools
    messages=history if history is not None else prompt_material(sys,user)
    body={'model':model,'input':messages,'max_output_tokens':max_output_tokens} if mode=='responses' else {'model':model,'messages':messages,'max_tokens':max_output_tokens}
    body['tools']=format_tools(tools,mode)
    return json.dumps(body)

def request_character_budget(analysis):
    return analysis.get('max_request_characters',analysis.get('max_input_characters',180000))

def _run_readonly_tools(cfg,run,iid,entry):
    cid,label=_start_container(entry['image_id'],run.name,iid)
    try:
        repo=_locate_repo(cid); tools=ReadOnlyRepoTools(cid,repo)
        return cid,label,repo,tools
    except Exception:
        import subprocess
        subprocess.run(['docker','rm','-f',cid],capture_output=True,timeout=30); raise

def analyze_task(cfg,run_dir,iid,provider=None):
    run=Path(run_dir); case=run/'cases'/iid; bundle=load_json(case/'evidence_bundle.json'); meta_path=case/'analysis_manifest.json'
    if meta_path.exists():
        old=load_json(meta_path)
        if old.get('status')=='succeeded' and old.get('analysis_flow_version')==ANALYSIS_FLOW_VERSION and old.get('input_bundle_sha256')==sha256_file(case/'evidence_bundle.json') and old.get('prompt_hashes')==prompt_hashes() and old.get('analysis_config_hash')==analysis_config_hash(cfg): return old
    pconf=cfg.get('provider',{}); key=read_key(pconf)
    provider=provider or OpenAICompatible(pconf,key)
    sys=(ROOT/'prompts/feasibility_system.md').read_text(); model_bundle=compact_model_bundle(bundle); user=build_user(model_bundle)
    mode=pconf.get('api_mode'); budget=request_character_budget(cfg.get('analysis',{}))
    request_json=serialized_request(sys,user,TOOL_DEFS,mode,pconf.get('model'),max_output_tokens=pconf.get('max_output_tokens',3500)); actual_chars=len(request_json); request_bytes=len(request_json.encode('utf-8'))
    view_path=case/'model_input_view.json'; write_json(view_path,model_bundle)
    if actual_chars>budget:
        manifest={'instance_id':iid,'status':'failed_input_budget','errors':[f'complete serialized request exceeds max_input_characters ({actual_chars} > {budget}); no request sent'],'request_count':0,'tool_call_count':0,'model_input_characters':actual_chars,'model_request_size_bytes_estimate':request_bytes,'input_bundle_sha256':sha256_file(case/'evidence_bundle.json'),'input_view_sha256':sha256_file(view_path),'analysis_flow_version':ANALYSIS_FLOW_VERSION,'analysis_config_hash':analysis_config_hash(cfg),'prompt_hashes':prompt_hashes(),'schema_sha256':sha256_file(SCHEMA_PATH),'real_request_enabled':False}
        write_json(case/'analysis_manifest.json',manifest); return manifest
    calls=[]; repairs=0; errors=[]; raw_initial=None; raw_repair=None; result=None; started=time.time(); status='failed_api'; tool_log=[]; cid=None
    try:
        entry=next(x for x in load_json(run/'input_snapshot.json')['snapshot_tasks'] if x['instance_id']==iid)
        cid,label,repo,tools=_run_readonly_tools(cfg,run,iid,entry)
        history=None; response=None; tool_budget=cfg.get('analysis',{}).get('max_tool_calls',12); rounds=cfg.get('analysis',{}).get('max_rounds',4); budget_exhausted=False
        for turn in range(rounds):
            next_request=serialized_request(sys,user,TOOL_DEFS,mode,pconf.get('model'),history=history,max_output_tokens=pconf.get('max_output_tokens',3500))
            if len(next_request)>budget:
                status='failed_input_budget'; errors=[f'complete serialized request exceeds max_input_characters ({len(next_request)} > {budget}); request not sent']; break
            request_bytes=max(request_bytes,len(next_request.encode('utf-8'))); actual_chars=max(actual_chars,len(next_request))
            response=retry_call(provider,sys,user,pconf.get('max_retries',2),tools=TOOL_DEFS,history=history)
            calls.append(response)
            requested=response.get('tool_calls') or []
            if not requested: break
            # Tool protocol continuation history differs by API. Keep bounded structured records.
            if pconf.get('api_mode')=='responses':
                if history is None: history=[{'role':'system','content':sys},{'role':'user','content':user}]
                # Append model call items except the output_text summary (the tool_call
                # object plus function_call_output pair is the complete continuation).
                history.extend(x for x in response['raw'].get('output',[]) if x.get('type')=='function_call')
            else:
                if history is None: history=[{'role':'system','content':sys},{'role':'user','content':user}]
                choice=response['raw']['choices'][0]['message']; history.append(choice)
            for tc in requested:
                if len(tool_log)>=tool_budget:
                    budget_exhausted=True; errors.append('read-only tool budget exhausted before all requested calls'); break
                args=json.loads(tc.get('arguments') or '{}') if isinstance(tc.get('arguments'),str) else (tc.get('arguments') or {})
                try:
                    output=tools.call(tc['name'],args); content={'returncode':output.returncode,'stdout':output.stdout[:30000],'stderr':output.stderr[:3000]}
                except Exception as te: content={'error_type':type(te).__name__,'error':' '.join(str(te).split())[:500]}
                tool_log.append({'name':tc.get('name'),'arguments':args,'result':content})
                if pconf.get('api_mode')=='responses': history.append({'type':'function_call_output','call_id':tc.get('call_id'),'output':json.dumps(content,ensure_ascii=False)})
                else: history.append({'role':'tool','tool_call_id':tc.get('call_id'),'content':json.dumps(content,ensure_ascii=False)})
            if budget_exhausted: break
        raw_initial=response
        if raw_initial is None: raise RuntimeError('no model response')
        if status=='failed_input_budget':
            result=None
        elif budget_exhausted:
            status='failed_tool_budget'; errors=['read-only tool budget exhausted; analysis stopped without accepting a partial answer']; result=None
        elif raw_initial.get('tool_calls'):
            status='failed_round_limit'; errors=['analysis round limit reached while model still requested tools; no partial answer accepted']; result=None
        else:
            status='failed_api'
        if status not in ('failed_tool_budget','failed_round_limit','failed_input_budget'):
            try: result=extract_json(raw_initial['text']); errors=validate(result,iid,bundle)
            except Exception as e: errors=[type(e).__name__+': '+str(e)]
        if status not in ('failed_tool_budget','failed_round_limit','failed_input_budget') and errors and cfg.get('analysis',{}).get('maximum_repairs',1)>0:
            repair=(ROOT/'prompts/json_repair.md').read_text()
            repair=repair.replace('{{SCHEMA}}',json.dumps(SCHEMA,ensure_ascii=False)).replace('{{ERRORS}}',json.dumps(errors)).replace('{{RESPONSE}}',raw_initial['text'])
            if any(x in repair for x in ('{{SCHEMA}}','{{ERRORS}}','{{RESPONSE}}')): raise ValueError('unresolved repair prompt placeholder')
            repair_request=serialized_request(sys,repair,None,mode,pconf.get('model'),max_output_tokens=pconf.get('max_output_tokens',3500))
            if len(repair_request)>budget:
                status='failed_input_budget'; errors=[f'complete serialized repair request exceeds max_input_characters ({len(repair_request)} > {budget}); repair not sent']
                repair=None
            else:
                actual_chars=max(actual_chars,len(repair_request)); request_bytes=max(request_bytes,len(repair_request.encode('utf-8')))
            if repair is None: raw_repair=None
            else:
                raw_repair=retry_call(provider,sys,repair,pconf.get('max_retries',2),tools=None); calls.append(raw_repair); repairs=1
                try: result=extract_json(raw_repair['text']); errors=validate(result,iid,bundle)
                except Exception as e: errors=[type(e).__name__+': '+str(e)]
        if status not in ('failed_tool_budget','failed_round_limit','failed_input_budget'):
            if errors: status='failed_schema_validation'
            else: status='succeeded'
    except Exception as e: status='failed_api'; errors=[type(e).__name__+': '+' '.join(str(e).split())[:800]]
    if cid:
        import subprocess
        subprocess.run(['docker','rm','-f',cid],capture_output=True,timeout=30)
    if calls: write_json(case/'model_calls.json',[x['raw'] for x in calls])
    if raw_initial: write_json(case/'model_response.json',raw_initial['raw'])
    if raw_repair: write_json(case/'repair_response.json',raw_repair['raw'])
    if status=='succeeded': write_json(case/'analysis_result.json',result)
    usage=_usage_sum(calls)
    write_json(case/'tool_calls.json',tool_log)
    manifest={'instance_id':iid,'status':status,'started_at':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime(started)),'completed_at':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'configured_model':pconf.get('model'),'models_returned':sorted({x.get('model') for x in calls if x.get('model')}),'request_count':len(calls),'initial_request_count':1 if raw_initial else 0,'repair_count':repairs,'retry_count':sum(x.get('retries',0) for x in calls),'tool_call_count':len(tool_log),'usage':usage,'errors':errors,'input_bundle_sha256':sha256_file(case/'evidence_bundle.json'),'input_view_sha256':sha256_file(view_path),'prompt_hashes':prompt_hashes(),'schema_sha256':sha256_file(SCHEMA_PATH),'analysis_flow_version':ANALYSIS_FLOW_VERSION,'analysis_config_hash':analysis_config_hash(cfg),'model_input_characters':actual_chars,'model_request_size_bytes_estimate':request_bytes,'elapsed_seconds':sum(x.get('elapsed_seconds',0) for x in calls),'real_request_enabled':True}
    write_json(meta_path,manifest)
    return manifest

def prompt_hashes():
    return {p.name:sha256_file(p) for p in (ROOT/'prompts').glob('*.md')}
