import json,time,urllib.error,urllib.request

class ProviderError(Exception):
    def __init__(self,message,status=None): self.status=status; super().__init__(message)

def format_tools(tools, mode):
    """Translate the canonical read-only tool catalog to each wire protocol."""
    if not tools: return None
    if mode == 'responses':
        return [{'type':'function','name':x['name'],'description':x['description'],'parameters':x['parameters']} for x in tools]
    if mode == 'chat_completions':
        return [{'type':'function','function':{'name':x['name'],'description':x['description'],'parameters':x['parameters']}} for x in tools]
    raise ValueError('api_mode must be responses or chat_completions')

class OpenAICompatible:
    def __init__(self,config,key): self.config=config; self.key=key
    def complete(self,system,user,tools=None,history=None):
        mode=self.config.get('api_mode'); base=self.config.get('base_url','').rstrip('/'); model=self.config.get('model')
        if mode not in ('responses','chat_completions'): raise ValueError('api_mode must be responses or chat_completions')
        endpoint=base+('/responses' if mode=='responses' else '/chat/completions')
        body={'model':model}
        if mode=='responses':
            body['input']=history if history is not None else [{'role':'system','content':system},{'role':'user','content':user}]
            body['max_output_tokens']=self.config.get('max_output_tokens',3500)
            if tools: body['tools']=format_tools(tools,mode)
        else:
            body['messages']=history if history is not None else [{'role':'system','content':system},{'role':'user','content':user}]
            body['max_tokens']=self.config.get('max_output_tokens',3500)
            if tools: body['tools']=format_tools(tools,mode)
        req=urllib.request.Request(endpoint,data=json.dumps(body).encode(),headers={'Authorization':'Bearer '+self.key,'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(req,timeout=self.config.get('request_timeout_seconds',900)) as r: data=json.loads(r.read()); status=r.status
        except urllib.error.HTTPError as e: raise ProviderError(f'HTTP {e.code}',e.code)
        except TimeoutError: raise ProviderError('request timeout')
        except urllib.error.URLError as e: raise ProviderError('connection error: '+type(e.reason).__name__)
        if mode=='responses':
            text=data.get('output_text')
            if text is None: text=''.join(c.get('text','') for item in data.get('output',[]) for c in item.get('content',[]) if c.get('type')=='output_text')
            tool_calls=[{'name':item.get('name'),'arguments':item.get('arguments'),'call_id':item.get('call_id'),'raw':item} for item in data.get('output',[]) if item.get('type')=='function_call']
        else:
            msg=data['choices'][0]['message']; text=msg.get('content') or ''
            tool_calls=[{'name':x.get('function',{}).get('name'),'arguments':x.get('function',{}).get('arguments'),'call_id':x.get('id'),'raw':x} for x in (msg.get('tool_calls') or [])]
        return {'text':text,'tool_calls':tool_calls,'raw':data,'model':data.get('model'),'status':status,'usage':data.get('usage'),'started_at':None,'completed_at':None}

def retry_call(provider,system,user,max_retries,tools=None,history=None):
    attempts=0
    while True:
        start=time.monotonic()
        try:
            try: r=provider.complete(system,user,tools=tools,history=history)
            except TypeError as e:
                if tools is not None or history is not None: raise
                # Compatibility for tiny legacy test doubles with the original signature.
                r=provider.complete(system,user)
            r['retries']=attempts; r['elapsed_seconds']=time.monotonic()-start; return r
        except ProviderError as e:
            if attempts>=max_retries or (e.status is not None and e.status not in (429,500,502,503,504)) or (e.status is None and 'timeout' not in str(e) and 'connection error' not in str(e)): raise
            time.sleep(min(2**attempts,8)); attempts+=1
