"""Optional C workflow: preserve Agent-authored analysis versions without grading them."""
from __future__ import annotations

import hashlib
import json
import subprocess
import base64
from pathlib import Path

VERSION = 'self-analysis-c-v1'
CONTROL_PATH = '/tmp/mini-swe-agent-control-c/analysis.md'
MAX_CHARS_DEFAULT = 12000


class AnalysisRecorder:
    def __init__(self, *, env, evidence_dir, max_chars=MAX_CHARS_DEFAULT, redact=lambda x: x):
        if not isinstance(max_chars, int) or isinstance(max_chars, bool) or not 1000 <= max_chars <= 32000:
            raise ValueError('self-analysis max_characters must be an integer in [1000, 32000]')
        self.env = env
        self.directory = Path(evidence_dir)
        self.directory.mkdir(parents=True, exist_ok=False)
        self.max_chars = max_chars
        self.redact = redact
        self.version = 0
        self.last_digest = None
        self.events = []
        self.events_seen = set()
        self.persistence_errors = []
        self.latest = None
        self.current_request_index = 0
        self.pending_notes = {}

    def _exec(self, command):
        timeout = self.env.config.command_timeout_seconds
        if self.env.deadline:
            timeout = self.env.deadline.timeout(timeout)
        proc = subprocess.run(['docker', 'exec', self.env.config.container_id, '/bin/bash', '-c', command],
                              capture_output=True, timeout=timeout)
        if self.env.deadline:
            self.env.deadline.remaining()
        return proc

    def _candidate_state(self):
        command = (
            'set -e; cd "$1"; '
            'tree=$(cat /tmp/implementation-pilot-baseline-tree); '
            'status=$(GIT_OPTIONAL_LOCKS=0 git -c safe.directory="$PWD" status --porcelain=v1 --untracked-files=all); '
            'workdiff=$(GIT_OPTIONAL_LOCKS=0 git -c safe.directory="$PWD" diff --no-ext-diff --no-textconv --full-index "$tree"); '
            'stagediff=$(GIT_OPTIONAL_LOCKS=0 git -c safe.directory="$PWD" diff --cached --no-ext-diff --no-textconv --full-index "$tree"); '
            'printf "%s\\n" "$status"; { printf "%s\\n" "$workdiff"; printf "%s\\n" "$stagediff"; } | sha256sum'
        )
        try:
            p = self._exec("bash -c " + _quote(command) + " bash " + _quote(self.env.config.repository_path))
        except Exception as exc:
            return {'observable': False, 'error': self.redact(type(exc).__name__ + ': ' + str(exc))}
        if p.returncode:
            return {'observable': False, 'error': self.redact(p.stderr.decode(errors='replace')[-600:])}
        lines = p.stdout.decode(errors='replace').splitlines()
        return {'observable': True, 'status_lines': lines[:-1], 'diff_sha256': lines[-1].split()[0] if lines else None}

    def after_action(self, *, request_index, action_index, command):
        # Reject symlinks and non-regular files before reading; bound bytes before UTF-8 decode.
        q = _quote(CONTROL_PATH)
        check = f'test ! -L /tmp/mini-swe-agent-control-c && test ! -L {q} && test -f {q} || exit 44; head -c {self.max_chars * 4 + 1} {q} | base64 -w0'
        try:
            proc = self._exec("bash -c " + _quote(check))
        except Exception as exc:
            proc = None
            state = 'read_error'
            error = self.redact(type(exc).__name__ + ': ' + str(exc))
            raw = None
        if proc is None:
            pass
        elif proc.returncode == 44:
            state = 'missing_or_unsafe'
            error = 'control Markdown is missing, a symlink, or not a regular file'
            raw = None
        elif proc.returncode:
            state = 'read_error'
            error = self.redact(proc.stderr.decode(errors='replace')[-600:]) or f'reader returncode {proc.returncode}'
            raw = None
        else:
            try:
                captured=base64.b64decode(proc.stdout,validate=True)
                if len(captured)>self.max_chars*4:
                    state = 'oversized'
                    error = f'analysis exceeds {self.max_chars} characters; full content was not captured'
                else:
                    raw = captured.decode('utf-8', errors='strict')
                    if len(raw)>self.max_chars:
                        state='oversized';error=f'analysis exceeds {self.max_chars} characters; full content was not captured'
                    elif not raw.strip():
                        state='incomplete';error='analysis file is empty; completeness is not automatically judged'
                    else:
                        state='readable';error=None
            except UnicodeDecodeError as exc:
                raw = captured.decode('utf-8', errors='replace') if 'captured' in locals() else ''
                state = 'decode_error'
                error = f'analysis is not valid UTF-8 at byte {exc.start}; captured text uses replacement characters'
            except Exception as exc:
                raw=None;state='read_error';error=f'bounded read decoding failed: {type(exc).__name__}: {exc}'
        content = self.redact(raw) if raw is not None else None
        digest = hashlib.sha256(content.encode()).hexdigest() if content is not None else f'{state}:{error}'
        if digest == self.last_digest:
            return None
        if state != 'readable' and digest in self.events_seen:
            return None
        self.events_seen.add(digest)
        self.version += 1
        event = {
            'version': self.version, 'workflow_version': VERSION,
            'request_index': request_index, 'action_index': action_index,
            'command_sha256': hashlib.sha256(self.redact(command).encode()).hexdigest(),
            'capture_status': state, 'capture_error': error, 'characters': len(content) if content is not None else None,
            'content_sha256': hashlib.sha256(content.encode()).hexdigest() if content is not None else None,
            'content': content, 'candidate_state_at_capture': self._candidate_state(),
            'self_report_unverified': True,
        }
        path = self.directory / f'analysis-{self.version:04d}.json'
        markdown_path = self.directory / f'analysis-{self.version:04d}.md'
        try:
            if state == 'readable':
                with markdown_path.open('x', encoding='utf-8') as f:
                    f.write(content)
                    if not content.endswith('\n'):f.write('\n')
            with path.open('x', encoding='utf-8') as f:
                json.dump(event, f, ensure_ascii=False, indent=2)
                f.write('\n')
        except Exception as exc:
            failure = f'{type(exc).__name__}: {self.redact(str(exc))}'
            self.persistence_errors.append({'version':self.version,'error':failure,'intended_path':str(path),'markdown_path':str(markdown_path) if state=='readable' else None})
            event['capture_status'] = 'evidence_persistence_error'
            event['capture_error'] = failure
            event['evidence_persistence_error'] = failure
            content = json.dumps(event, ensure_ascii=False, sort_keys=True)
            digest = hashlib.sha256(content.encode()).hexdigest()
            self.last_digest = f'evidence_persistence_error:{digest}'
            self.latest = event
            self.events.append({'version':self.version,'request_index':request_index,'action_index':action_index,
                                'command_sha256':event['command_sha256'],'capture_status':event['capture_status'],
                                'capture_error':failure,'characters':event['characters'],'content_sha256':event['content_sha256'],
                                'candidate_state_at_capture':event['candidate_state_at_capture'],
                                'intended_evidence_path':str(path),'intended_markdown_path':str(markdown_path) if state=='readable' else None,'self_report_unverified':True})
            return f"[C SELF-ANALYSIS CAPTURE v{self.version}; evidence persistence failed: {failure}; the original action continues and the failure is recorded in the result]"
        summary = {k: event[k] for k in ('version','request_index','action_index','command_sha256','capture_status','capture_error','characters','content_sha256','candidate_state_at_capture')}
        summary['evidence_path'] = str(path) if not self.persistence_errors or self.persistence_errors[-1].get('version')!=self.version else None
        summary['markdown_path'] = str(markdown_path) if state=='readable' and summary['evidence_path'] else None
        if summary['evidence_path'] is None:summary['intended_evidence_path']=str(path)
        summary['self_report_unverified'] = True
        self.events.append(summary)
        self.last_digest = digest
        self.latest = event
        if state == 'readable':
            # Full bounded content is returned once as an ordinary observation so
            # the next request can see the plan without repeated automatic injection.
            return f"[C SELF-ANALYSIS SNAPSHOT v{self.version}; Agent-authored, unverified; request {request_index}, action {action_index}]\n{content}\n[/C SELF-ANALYSIS SNAPSHOT]"
        note=f"[C SELF-ANALYSIS CAPTURE v{self.version}; not accepted as a complete analysis: {state}; {error}; Agent-authored evidence retained at {path}]"
        self.pending_notes[(request_index,action_index)]=note
        return note

    def before_request(self, request_index):
        self.current_request_index = request_index

    def serialize(self):
        return {'enabled': True, 'version': VERSION, 'control_path': CONTROL_PATH,
                'max_characters': self.max_chars, 'latest_version': self.version,
                'events': self.events, 'persistence_errors':self.persistence_errors,
                'self_report_unverified': True}

    def note_capture_error(self, *, request_index, action_index, command, exc):
        self.version += 1
        error = f'{type(exc).__name__}: {self.redact(str(exc))}'
        event={'version':self.version,'workflow_version':VERSION,'request_index':request_index,
               'action_index':action_index,'command_sha256':hashlib.sha256(self.redact(command).encode()).hexdigest(),
               'capture_status':'recorder_error','capture_error':error,'characters':None,'content_sha256':None,
               'content':None,'candidate_state_at_capture':self._candidate_state(),'self_report_unverified':True}
        return self._persist_failure_event(event)

    def _persist_failure_event(self, event):
        self.version=event['version'];error=event['capture_error']
        request_index=event['request_index'];action_index=event['action_index']
        marker=f"{event['capture_status']}:{error}"
        if marker in self.events_seen:return None
        self.events_seen.add(marker)
        marker=f"{event['capture_status']}:{error}"
        if marker in self.events_seen:return None
        self.events_seen.add(marker)
        event = {'version':self.version,'workflow_version':VERSION,'request_index':request_index,
                 'action_index':action_index,'command_sha256':event['command_sha256'],
                 'capture_status':event['capture_status'],'capture_error':error,'characters':None,'content_sha256':None,
                 'content':None,'candidate_state_at_capture':event['candidate_state_at_capture'],
                 'self_report_unverified':True}
        path=self.directory/f'analysis-{self.version:04d}.json'
        markdown_path=self.directory/f'analysis-{self.version:04d}.md'
        try:
            with path.open('x',encoding='utf-8') as f:
                json.dump(event,f,ensure_ascii=False,indent=2);f.write('\n')
        except Exception as persist_exc:
            persist_error=f'{type(persist_exc).__name__}: {self.redact(str(persist_exc))}'
            self.persistence_errors.append({'version':self.version,'error':persist_error,'intended_path':str(path)})
            event['capture_status']='evidence_persistence_error';event['evidence_persistence_error']=persist_error
            self.events.append({'version':self.version,'request_index':request_index,'action_index':action_index,
                                'command_sha256':event['command_sha256'],'capture_status':'evidence_persistence_error',
                                'capture_error':persist_error,'characters':None,'content_sha256':None,
                                'candidate_state_at_capture':event['candidate_state_at_capture'],
                                'intended_evidence_path':str(path),'self_report_unverified':True})
            return f"[C SELF-ANALYSIS CAPTURE v{self.version}; evidence persistence failed: {persist_error}; original action continues]"
        summary={k:event[k] for k in ('version','request_index','action_index','command_sha256','capture_status','capture_error','characters','content_sha256','candidate_state_at_capture')}
        summary['evidence_path']=str(path) if not self.persistence_errors or self.persistence_errors[-1].get('version')!=self.version else None
        if summary['evidence_path'] is None:summary['intended_evidence_path']=str(path)
        summary['self_report_unverified']=True;self.events.append(summary)
        note=f"[C SELF-ANALYSIS CAPTURE v{self.version}; recorder error was preserved: {error}; not a compliance judgment]"
        self.pending_notes[(request_index,action_index)]=note
        return note

    def consume_pending_note(self,request_index,action_index):
        return self.pending_notes.pop((request_index,action_index),None) is not None


def _quote(text):
    # For fixed internal paths/commands; use shell single-quote escaping.
    return "'" + str(text).replace("'", "'\\''") + "'"


def wrap_environment(env, recorder):
    """Observe every completed action; do not classify whether it edited implementation."""
    original = env.execute

    def execute(action, cwd='', *, timeout=None):
        request_index=recorder.current_request_index
        action_index=getattr(env,'action_index',0)+1
        try:
            result = original(action, cwd=cwd, timeout=timeout)
        except BaseException:
            # Exact submission raises Submitted; still retain the final action
            # association without changing its control-flow semantics.
            try:
                recorder.after_action(request_index=request_index,
                                      action_index=action_index,
                                      command=action.get('command', ''))
            except Exception as exc:
                recorder.note_capture_error(request_index=request_index,
                                            action_index=action_index,
                                            command=action.get('command', ''), exc=exc)
            raise
        # ContainerEnvironment already executed the command through this wrapper;
        # perform capture here exactly once and append the observation.
        try:
            note=recorder.after_action(request_index=request_index,action_index=action_index,command=action.get('command',''))
        except Exception as exc:
            note=recorder.note_capture_error(request_index=request_index,action_index=action_index,command=action.get('command',''),exc=exc)
        if note:
            result=dict(result);result['output']=(result.get('output','')+'\n'+note).strip()
        return result

    env.execute = execute
    return env


def install_agent_hooks(agent, recorder):
    """Set current request association and preserve the initial analysis visibly."""
    original_query = agent.query

    def query(*args, **kwargs):
        recorder.before_request(agent.n_calls + 1)
        return original_query(*args, **kwargs)

    agent.query = query
    original_serialize = agent.serialize

    def serialize(*extra):
        return original_serialize({'self_analysis': recorder.serialize()}, *extra)

    agent.serialize = serialize
    return agent
