"""Explicit resource-only policy. Stagnation v1 is observation-only: workspace state unknown."""
import copy,hashlib,json
from pathlib import Path
import yaml

def apply_policy(config,config_path,policy_path):
    path=Path(policy_path).resolve();raw=path.read_bytes();p=yaml.safe_load(raw)
    expected={'version':'jq-ac-runtime-unlimited-v1','token_limit':{'enabled':False},'max_steps':0,'development_seconds':3600,'stagnation':{'version':'identical-action-observer-v1','mode':'record_only','threshold':10}}
    if p!=expected:raise ValueError('unsupported runtime policy fields or values; only the frozen resource policy is accepted')
    # Resource-only wiring: retain canonical A/C and permit the existing B workflow.
    legacy = config.get('entry_profile') == 'legacy-canonical-v1' and config.get('workflow', {}).get('mode') == 'legacy'
    design = config.get('workflow', {}).get('mode') == 'explicit-design-state-v1' and not config.get('self_analysis', {}).get('enabled')
    if not (legacy or design) or config.get('submission_language_gate', {}).get('enabled'):
        raise ValueError('runtime policy requires canonical A/C or explicit-design B without gate')
    c=copy.deepcopy(config);before=copy.deepcopy(c['limits'])
    c['limits'].update(max_total_tokens=None,max_steps=0,total_runtime_seconds=3600)
    identity={'version':p['version'],'path':str(path),'sha256':hashlib.sha256(raw).hexdigest(),'original_config_path':str(Path(config_path).resolve()),'original_config_sha256':hashlib.sha256(Path(config_path).read_bytes()).hexdigest(),'token_limit_enabled':False,'effective_limits':c['limits'],'overrides':{k:{'before':before.get(k),'after':c['limits'][k],'source':str(path)} for k in ('max_total_tokens','max_steps','total_runtime_seconds')},'stagnation':p['stagnation']}
    return c,identity

class Observer:
    def __init__(self,path,settings):self.path=Path(path);self.settings=settings;self.previous=None;self.sequence=[]
    def observe(self,request,action,command,result):
        material={'command':command,'returncode':result.get('returncode'),'output':result.get('output'),'exception_info':result.get('exception_info')}
        fingerprint=hashlib.sha256(json.dumps(material,sort_keys=True).encode()).hexdigest()
        self.sequence=self.sequence+[{'request_index':request,'action_index':action}] if fingerprint==self.previous else [{'request_index':request,'action_index':action}]
        self.previous=fingerprint
        rec={'version':self.settings['version'],'request_index':request,'action_index':action,'command':command,'returncode':result.get('returncode'),'output_sha256':hashlib.sha256(str(result.get('output')).encode()).hexdigest(),'feedback_fingerprint':fingerprint,'consecutive_identical_count':len(self.sequence),'threshold':self.settings['threshold'],'suspected_stagnation':len(self.sequence)>=self.settings['threshold'],'stopped':False,'state_fingerprint':None,'observation_gap':'arbitrary shell effects and complete task state not reliably observable; record only; deadline remains authoritative','sequence':self.sequence if len(self.sequence)>=self.settings['threshold'] else []}
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.path.open('a') as f:f.write(json.dumps(rec,ensure_ascii=False)+'\n')

def install_observer(agent,env,path,settings):
    observer=Observer(path,settings);original=env.execute
    def execute(action,*args,**kwargs):
        result=original(action,*args,**kwargs)
        observer.observe(getattr(agent.model,'request_records',[{}])[-1].get('request_index') if getattr(agent.model,'request_records',[]) else None,env.action_index,env.redact(action.get('command','')),result)
        return result
    env.execute=execute
    return observer
