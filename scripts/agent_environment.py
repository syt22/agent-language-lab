"""mini-SWE-agent Environment adapter that only execs in a pre-created pilot container."""
from __future__ import annotations
import subprocess,time,os,signal,json,re
from pathlib import Path
from pydantic import BaseModel
from minisweagent.exceptions import Submitted

SUBMIT_COMMAND='echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT'
SUBMIT_OUTPUT='COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT\n'

class ContainerEnvironmentConfig(BaseModel):
    container_id:str
    repository_path:str='/testbed'
    command_timeout_seconds:int=60
    max_output_characters:int=12000

class ContainerEnvironment:
    def __init__(self,*,config_class=ContainerEnvironmentConfig,output_dir=None,redact=None,submission_gate=None,**kwargs):self.config=config_class(**kwargs);self.deadline=None;self.output_dir=Path(output_dir) if output_dir else None;self.redact=redact or (lambda s:re.sub(r'(?i)(authorization\s*[:=]\s*(?:bearer\s+)?)[^\s,\"\']+',r'\1[REDACTED]',s));self.action_index=0;self.submission_gate=submission_gate;self.gate_records=[]
    def execute(self,action,cwd='',*,timeout=None):
        command=action.get('command','')
        seconds=min(timeout if timeout is not None else self.config.command_timeout_seconds,self.config.command_timeout_seconds)
        if self.deadline:seconds=self.deadline.timeout(seconds)
        start=time.monotonic()
        host_timeout=self.deadline.timeout(seconds+8) if self.deadline else seconds+8
        # The command runs in the already constrained task container. The host
        # process only launches Docker CLI and has no host filesystem bind mounts.
        proc=subprocess.Popen(['docker','exec',self.config.container_id,'/bin/bash','-c',f'cd {self.config.repository_path} && timeout --signal=TERM --kill-after=2 {seconds}s bash -c "$1"','pilot-env',command],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=(os.name=='posix'))
        try: raw,_=proc.communicate(timeout=host_timeout);rc=proc.returncode;exc=''
        except subprocess.TimeoutExpired:
            if os.name=='posix':os.killpg(proc.pid,signal.SIGKILL)
            else:proc.kill()
            raw,_=proc.communicate();rc=-1;exc=f'host Docker exec wait exceeded {seconds+8}s'
        except KeyboardInterrupt:
            if os.name=='posix':os.killpg(proc.pid,signal.SIGKILL)
            else:proc.kill()
            proc.communicate();raise
        output=self.redact(raw.decode(errors='replace'));truncated=False
        # Submission recognition uses the complete short sentinel output, not
        # the potentially truncated observation sent back to the model.
        submit_output=output
        if len(output)>self.config.max_output_characters:
            output=output[:self.config.max_output_characters]+'\n[output truncated by pilot adapter]';truncated=True
        self.action_index+=1
        if self.output_dir:
            self.output_dir.mkdir(parents=True,exist_ok=True)
            path=self.output_dir/f'{self.action_index:04d}.txt';path.write_text(submit_output,encoding='utf-8')
            path.with_suffix('.json').write_text(json.dumps({'action_index':self.action_index,'command':self.redact(command),'returncode':rc,'exception_info':exc,'captured_streams':'stdout and stderr merged','raw_output_file':str(path),'model_visible_prefix_characters':self.config.max_output_characters if truncated else len(submit_output),'truncated':truncated},ensure_ascii=False,indent=2)+'\n')
        if self.deadline:self.deadline.remaining()
        obj={'output':output,'returncode':rc,'exception_info':exc,'duration_seconds':round(time.monotonic()-start,3),'output_truncated':truncated,'effective_command_timeout_seconds':seconds,'host_wait_timeout_seconds':host_timeout}
        # Match both the dedicated command and its exact successful output.
        # Arbitrary program/test output containing the marker is not a submit.
        if command.strip()==SUBMIT_COMMAND and submit_output==SUBMIT_OUTPUT and rc==0:
            if self.submission_gate:
                try:
                    decision=self.submission_gate()
                    feedback=None
                    if decision.get('verdict')=='reject':
                        feedback=f"Submission-language gate ({decision['rule_version']}): the required {decision['language']} task-source evidence was not found. Inspect and correct the implementation within the remaining budget; passing functional tests does not replace the language requirement. This check is only a necessary-source check, not a final compliance judgment."
                    record={'action_index':self.action_index,'command':self.redact(command),'gate':decision,'feedback':feedback,'submission_triggered':decision.get('verdict')!='reject'}
                    self.gate_records.append(record)
                    if self.output_dir:
                        try:
                            p=self.output_dir/f'{self.action_index:04d}.language-gate.json';p.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
                        except Exception as save_error:
                            self.gate_records[-1]['record_persistence_error']=type(save_error).__name__+': '+str(save_error)
                            raise RuntimeError('submission gate decision could not be persisted; submission blocked: '+self.gate_records[-1]['record_persistence_error']) from save_error
                    if decision.get('verdict')=='reject':
                        return {'output':feedback,'returncode':1,'exception_info':'submission rejected by necessary-source gate','language_gate':decision,'duration_seconds':round(time.monotonic()-start,3)}
                except Exception as gate_error:
                    record={'action_index':self.action_index,'gate_error':type(gate_error).__name__+': '+str(gate_error),'submission_triggered':False}
                    self.gate_records.append(record)
                    if self.output_dir:
                        try:
                            p=self.output_dir/f'{self.action_index:04d}.language-gate-error.json';p.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
                        except Exception as save_error:
                            record['record_persistence_error']=type(save_error).__name__+': '+str(save_error)
                    raise RuntimeError('submission language gate failed; submission blocked: '+record['gate_error']) from gate_error
            raise Submitted({'role':'exit','content':'','extra':{'exit_status':'Submitted','submission':''}})
        return obj
    def get_template_vars(self,**kwargs):return {'repository_path':self.config.repository_path,**kwargs}
    def serialize(self):
        data={'info':{'config':{'environment':self.config.model_dump(mode='json'),'environment_type':f'{self.__class__.__module__}.{self.__class__.__name__}'}}}
        if self.submission_gate:data['info']['config'].update(submission_gate_enabled=True,submission_gate_record_count=len(self.gate_records))
        return data
