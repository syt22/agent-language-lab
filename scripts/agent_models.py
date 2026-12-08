"""Deterministic acceptance model and usage-recording LiteLLM adapter."""
from __future__ import annotations
import json,os,time,re
from typing import Any
from minisweagent.exceptions import LimitsExceeded
from minisweagent.models.utils.actions_text import format_observation_messages

class MockTextModel:
    def __init__(self,actions,synthetic_usage):self.actions=list(actions);self.usage=list(synthetic_usage);self.calls=0;self.records=[];self.config=type('Cfg',(),{'model_name':'deterministic-mock'})()
    def format_message(self,**kwargs):return kwargs
    def query(self,messages,**kwargs):
        i=self.calls;self.calls+=1
        command=self.actions[i] if i<len(self.actions) else 'echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT\nMock acceptance complete'
        usage=self.usage[i] if i<len(self.usage) else {'prompt_tokens':20,'completion_tokens':8,'total_tokens':28}
        content=f'MOCK STEP {i+1}\n```mswea_bash_command\n{command}\n```'
        response={'mock':True,'model':'deterministic-mock','usage':usage,'content':content}
        self.records.append({'request_index':i+1,'usage':usage,'model':'deterministic-mock','synthetic':True})
        return {'role':'assistant','content':content,'extra':{'actions':[{'command':command}],'response':response,'usage':usage,'model':'deterministic-mock','synthetic_usage':True}}
    def format_observation_messages(self,message,outputs,template_vars=None):return format_observation_messages(outputs,observation_template='{% if output.exception_info %}<exception>{{output.exception_info}}</exception>\n{% endif %}<returncode>{{output.returncode}}</returncode>\n<output>\n{{output.output}}</output>',template_vars=template_vars)
    def get_template_vars(self,**kwargs):return {}
    def serialize(self):return {'info':{'config':{'model':{'model_name':'deterministic-mock','synthetic':True},'model_type':f'{self.__class__.__module__}.{self.__class__.__name__}'}}}

class UsageTextModel:
    """Uses mini-SWE-agent's own parser/retry loop contract; exposes API usage separately."""
    def __init__(self,*,api_key,max_retries=2,backoff_seconds=1,max_total_tokens=8000,litellm_retries=0,action_mode='text',response_dir=None,request_dir=None,**kwargs):
        # Initialize observable lifecycle state before constructing LiteLLM. The
        # runner may need to serialize this adapter after any later failure.
        self._api_key=api_key;self.max_retries=max_retries;self.backoff_seconds=backoff_seconds;self.max_total_tokens=max_total_tokens
        self.request_records=[];self._attempts=0;self._retries=0;self._last_error=None
        self.token_budget_exceeded=False;self.deadline=None
        from minisweagent.models.litellm_textbased_model import LitellmTextbasedModel
        from minisweagent.models.litellm_model import LitellmModel
        if action_mode not in ('text','native'):raise ValueError('invalid action mode')
        self.action_mode=action_mode
        from pathlib import Path
        self.response_dir=Path(response_dir) if response_dir else None
        self.request_dir=Path(request_dir) if request_dir else None
        self.request_snapshot_errors=[]
        # The adapter owns retries. Prevent LiteLLM's OpenAI SDK client from
        # retrying beneath each bounded adapter attempt.
        model_kwargs=dict(kwargs.pop('model_kwargs',{}) or {})
        # mini-SWE-agent's Pydantic config accepts only model_name and a
        # nested model_kwargs mapping. Flattened LiteLLM options passed by
        # callers would otherwise be silently discarded as unknown fields.
        for name in ('api_base','base_url','max_tokens','timeout','stream','thinking'):
            if name in kwargs:
                model_kwargs[name]=kwargs.pop(name)
        model_kwargs.update({'num_retries':litellm_retries,'max_retries':litellm_retries})
        kwargs['model_kwargs']=model_kwargs
        self._delegate=(LitellmModel if action_mode=='native' else LitellmTextbasedModel)(**kwargs);self.config=self._delegate.config
    def _query(self,messages,**kwargs):
        import litellm
        attempts=0;start=time.monotonic()
        while True:
            effective=dict(self.config.model_kwargs|kwargs)
            if self.action_mode=='native':
                from minisweagent.models.utils.actions_toolcall import BASH_TOOL
                effective['tools']=[BASH_TOOL]
            if self.deadline:effective['timeout']=self.deadline.timeout(effective.get('timeout',300))
            self._attempts+=1
            if self.request_dir:
                # Exact prepared messages at the transport boundary, not an HTTP
                # capture. Credentials/headers are deliberately not serialized.
                try:
                    import hashlib
                    self.request_dir.mkdir(parents=True,exist_ok=True)
                    material=self._redact({'request_index':len(self.request_records)+1,'attempt_index':attempts+1,'transport_attempt_index':self._attempts,'model':self.config.model_name,'messages':messages,'generation_parameters':{k:v for k,v in effective.items() if k in ('api_base','base_url','max_tokens','timeout','num_retries','max_retries','thinking','tools')}})
                    encoded=json.dumps(material,ensure_ascii=False,sort_keys=True).encode()
                    path=self.request_dir/f'{self._attempts:04d}.json'
                    with path.open('xb') as f:f.write(encoded)
                    with path.with_suffix('.sha256').open('x') as f:f.write(hashlib.sha256(encoded).hexdigest()+'\n')
                except Exception as ex:
                    self.request_snapshot_errors.append(self._redact(type(ex).__name__+': '+str(ex)))
                    raise RuntimeError('pre-send message persistence failed; request not sent') from ex
            try:
                response=litellm.completion(model=self.config.model_name,messages=messages,api_key=self._api_key,**effective)
                u=getattr(response,'usage',None)
                if hasattr(u,'model_dump'):u=u.model_dump()
                if not isinstance(u,dict):u={}
                details=u.get('completion_tokens_details') or {};prompt_details=u.get('prompt_tokens_details') or {}
                content=getattr(response.choices[0].message,'content',None) if getattr(response,'choices',None) else None
                try: raw=self._redact(response.model_dump(mode='json')); serialization_error=None
                except Exception as ex: raw=None;serialization_error=type(ex).__name__+': '+str(ex)
                record={'request_index':len(self.request_records)+1,'attempt_index':attempts+1,'response_complete':raw,'response_serialization_error':serialization_error,'returned_model':getattr(response,'model',None),'input_tokens':u.get('prompt_tokens',u.get('input_tokens')),'output_tokens':u.get('completion_tokens',u.get('output_tokens')),'total_tokens':u.get('total_tokens'),'reasoning_tokens':details.get('reasoning_tokens'),'cached_input_tokens':prompt_details.get('cached_tokens'),'usage_raw':u,'response_content':content,'retries_before_success':attempts,'network_api_retry':False,'elapsed_seconds':round(time.monotonic()-start,3),'synthetic':False,'format_error':False,'action_suppressed_by_token_budget':False,'effective_request_timeout_seconds':effective.get('timeout')}
                record=self._redact(record);self.request_records.append(record)
                if serialization_error:
                    raise RuntimeError('complete response serialization failed: '+serialization_error)
                if self.response_dir:
                    try:
                        self.response_dir.mkdir(parents=True,exist_ok=True)
                        with (self.response_dir/f"{record['request_index']:04d}.json").open('x') as f:
                            json.dump(record,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
                    except Exception as ex:
                        record['response_persistence_error']=type(ex).__name__+': '+str(ex)
                        raise RuntimeError('complete response persistence failed') from ex
                total=sum(r['total_tokens'] for r in self.request_records if isinstance(r.get('total_tokens'),int))
                return response
            except Exception as e:
                if isinstance(e,RuntimeError) and str(e).startswith(('complete response serialization failed','complete response persistence failed')):raise
                if attempts>=self.max_retries or not _retryable(e):
                    self.request_records.append(self._redact({'request_index':len(self.request_records)+1,'returned_model':None,'input_tokens':None,'output_tokens':None,'total_tokens':None,'reasoning_tokens':None,'cached_input_tokens':None,'usage_raw':None,'retry_attempt':attempts>0,'network_api_retry':attempts>0,'error_type':type(e).__name__,'error':' '.join(str(e).split())[:800],'synthetic':False,'format_error':False,'action_suppressed_by_token_budget':False}));raise
                self.request_records.append(self._redact({'request_index':len(self.request_records)+1,'returned_model':None,'input_tokens':None,'output_tokens':None,'total_tokens':None,'reasoning_tokens':None,'cached_input_tokens':None,'usage_raw':None,'retry_attempt':True,'network_api_retry':True,'error_type':type(e).__name__,'error':' '.join(str(e).split())[:800],'synthetic':False,'format_error':False,'action_suppressed_by_token_budget':False}))
                attempts+=1;self._retries+=1;self._last_error=type(e).__name__;self.deadline.sleep(self.backoff_seconds*attempts) if self.deadline else time.sleep(self.backoff_seconds*attempts)
    def _parse_actions(self,response):
        if self.action_mode!='text':return self._delegate._parse_actions(response)
        from agent_text_actions import parse
        from minisweagent.exceptions import FormatError
        content=response.choices[0].message.content or ''
        try:
            actions,evidence=parse(content)
        except FormatError as error:
            evidence=error.messages[0]['extra']['parser_evidence']
            self._persist_action_parse(content,evidence)
            raise
        self._persist_action_parse(content,evidence)
        return actions

    def _persist_action_parse(self,content,evidence):
        if not self.request_records:return
        rec=self.request_records[-1]
        rec['action_parse']=self._redact(evidence)
        if self.response_dir:
            path=self.response_dir/f"{rec['request_index']:04d}.action-parse.json"
            try:
                with path.open('x') as f:
                    json.dump(self._redact({'raw_content':content,**evidence}),f,ensure_ascii=False,indent=2)
                    f.flush();os.fsync(f.fileno())
            except Exception as error:
                rec['action_parse_persistence_error']=type(error).__name__+': '+str(error)
                raise RuntimeError('action parse persistence failed; action not executed') from error
    def query(self,messages,**kwargs):
        import time,litellm
        from minisweagent.models import GLOBAL_MODEL_STATS
        if self.token_budget_exceeded:
            raise LimitsExceeded({'role':'exit','content':'TokenBudgetExceeded','extra':{'exit_status':'TokenBudgetExceeded','submission':''}})
        if self.deadline:self.deadline.remaining()
        prepared=self._delegate._prepare_messages_for_api(messages)
        response=self._query(prepared,**kwargs)
        # Usage was persisted by _query even if a synchronous reply arrived late.
        rec=self.request_records[-1]
        cumulative=sum(r['total_tokens'] for r in self.request_records if isinstance(r.get('total_tokens'),int))
        self.token_budget_exceeded=self.max_total_tokens is not None and cumulative>self.max_total_tokens
        if self.deadline:
            from minisweagent.exceptions import TimeExceeded
            try:self.deadline.remaining()
            except TimeExceeded:
                rec['action_suppressed_by_time_budget']=True
                raise
        cost=self._delegate._calculate_cost(response);GLOBAL_MODEL_STATS.add(cost['cost'])
        try:actions=self._parse_actions(response)
        except Exception as e:
            # mini-SWE-agent's parser exception carries the malformed raw text.
            # Mirror it on the request record so message trimming cannot lose it.
            from minisweagent.exceptions import FormatError
            if isinstance(e,FormatError) and self.request_records:
                rec=self.request_records[-1];rec['format_error']=True
                messages=getattr(e,'messages',())
                if messages:
                    rec['format_error_output']=self._redact(messages[0].get('extra',{}).get('model_response') or '')
            raise
        rec=self.request_records[-1]
        cumulative=sum(r['total_tokens'] for r in self.request_records if isinstance(r.get('total_tokens'),int))
        if isinstance(rec.get('total_tokens'),int) and self.max_total_tokens is not None and cumulative>self.max_total_tokens:
            self.token_budget_exceeded=True;actions=[];rec['action_suppressed_by_token_budget']=True
        raw=rec.get('response_complete')
        message=response.choices[0].message.model_dump() if self.action_mode=='native' else {'role':'assistant','content':response.choices[0].message.content or ''}
        message['extra']={'actions':actions,'response':raw,'request_index':rec['request_index'],**cost,'usage':rec.get('usage_raw'),'model':rec.get('returned_model'),'timestamp':time.time(),'token_budget_exceeded':self.token_budget_exceeded}
        return self._redact(message)
    def format_message(self,**kwargs):return self._delegate.format_message(**kwargs)
    def format_observation_messages(self,*args,**kwargs):return self._delegate.format_observation_messages(*args,**kwargs)
    def get_template_vars(self,**kwargs):return self._delegate.get_template_vars(**kwargs)

    def _redact(self,value):
        if isinstance(value,str):
            text=value.replace(self._api_key,'[REDACTED]') if self._api_key else value
            return re.sub(r'(?i)(authorization\s*[:=]\s*(?:bearer\s+)?)[^\s,\"\']+',r'\1[REDACTED]',text)
        if isinstance(value,list):return [self._redact(v) for v in value]
        if isinstance(value,dict):return {k:self._redact(v) for k,v in value.items()}
        return value

    def serialize(self):
        data=self._delegate.serialize();model=data.get('info',{}).get('config',{}).get('model',{})
        if isinstance(model,dict):
            kwargs=model.get('model_kwargs')
            if isinstance(kwargs,dict):
                for key in ('api_key','key','Authorization','headers'):
                    if key in kwargs:kwargs[key]='[REDACTED]'
            model.pop('api_key',None)
        data['info']['config']['model']['usage_records']=self.request_records
        data['info']['config']['model']['request_snapshot_errors']=self.request_snapshot_errors
        data['info']['config']['model']['retry_count']=self._retries
        data['info']['config']['model']['token_budget_exceeded']=self.token_budget_exceeded
        data['info']['config']['model']['request_attempts']=self._attempts
        data['info']['config']['model']['token_usage_known']=bool(self.request_records) and all(isinstance(r.get('total_tokens'),int) for r in self.request_records)
        data['info']['config']['model']['format_error_count']=sum(bool(r.get('format_error')) for r in self.request_records)
        data['info']['config']['model']['network_api_retry_count']=sum(bool(r.get('network_api_retry')) for r in self.request_records)
        data['info']['config']['model']['budget_suppressed_request_count']=sum(bool(r.get('action_suppressed_by_token_budget')) for r in self.request_records)
        return data

def _retryable(exc):
    code=getattr(exc,'status_code',None)
    if code in (408,409,429,500,502,503,504):return True
    n=type(exc).__name__.lower();return any(x in n for x in ('timeout','connection','ratelimit','internalserver'))

def token_totals(records):
    out={k:None for k in ('input_tokens','output_tokens','total_tokens','reasoning_tokens','cached_input_tokens')}
    for key in out:
        vals=[r.get(key) for r in records if isinstance(r.get(key),int)]
        if vals and all(isinstance(r.get(key),int) for r in records):out[key]=sum(vals)
    return out
