import json, time, urllib.request, urllib.error

class APIError(Exception):
    def __init__(self,message,status=None): self.status=status; super().__init__(message)

class OpenAICompatibleProvider:
    def __init__(self,config,api_key): self.cfg=config; self.key=api_key
    def complete(self,system,user):
        mode=self.cfg.get('api_mode','responses'); base=self.cfg.get('base_url','').rstrip('/')
        endpoint=base+('/responses' if mode=='responses' else '/chat/completions')
        payload={'model':self.cfg['model'],'max_output_tokens':self.cfg.get('max_output_tokens',2500)}
        if mode=='responses': payload.update(input=[{'role':'system','content':system},{'role':'user','content':user}])
        else:
            payload.pop('max_output_tokens'); payload.update(max_tokens=self.cfg.get('max_output_tokens',2500),messages=[{'role':'system','content':system},{'role':'user','content':user}])
        req=urllib.request.Request(endpoint,data=json.dumps(payload).encode(),headers={'Authorization':'Bearer '+self.key,'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(req,timeout=self.cfg.get('timeout_seconds',900)) as resp: body=json.loads(resp.read()); status=resp.status
        except urllib.error.HTTPError as e: raise APIError(f'HTTP {e.code}',e.code)
        except TimeoutError: raise APIError('request timed out')
        except OSError as e:
            if isinstance(e,TimeoutError): raise APIError('request timed out')
            raise APIError(f'connection error: {type(e).__name__}')
        except urllib.error.URLError as e: raise APIError(f'connection error: {e.reason}')
        if mode=='responses':
            text=body.get('output_text')
            if text is None:
                text=''.join(part.get('text','') for item in body.get('output',[]) for part in item.get('content',[]) if part.get('type')=='output_text')
        else: text=body['choices'][0]['message']['content']
        return {'text':text,'raw':body,'status':status,'model':body.get('model'),'usage':body.get('usage',{})}

def call_with_retries(provider,system,user,retries):
    attempts=0
    while True:
        try:
            result=provider.complete(system,user); result['retries']=attempts; return result
        except APIError as e:
            if attempts>=retries or (e.status is not None and e.status not in (429,500,502,503,504)) or (e.status is None and 'timed out' not in str(e) and 'connection error' not in str(e)): raise
            time.sleep(min(2**attempts,8)); attempts+=1
