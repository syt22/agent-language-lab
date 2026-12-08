"""Optional explicit-design-state-v1. Structural checks only; no solution validation."""
from __future__ import annotations
import hashlib
import json
import subprocess
from pathlib import Path
from minisweagent.agents.default import DefaultAgent
from minisweagent.exceptions import InterruptAgentFlow
from agent_environment import SUBMIT_COMMAND

VERSION = 'explicit-design-state-v1'
CONTROL_PATH = '/tmp/mini-swe-agent-control/state.json'
MARKER = '[CURRENT_AGENT_WORK_RECORD]'
DESIGN_FIELDS = ('added_behavior', 'language_responsibilities', 'base_reuse', 'interfaces', 'build_validation', 'next_and_uncertain')
STATE_FIELDS = ('completed', 'blockers_or_discoveries', 'next_step', 'design_revision_reason')
REVIEW_FIELDS = ('files_and_functions', 'language_responsibilities', 'build_and_calls', 'verification_and_unresolved')


def workflow_prompt(language, max_chars=8000):
    return f'''
Optional workflow {VERSION}. The preassigned implementation language is {language}.
Completion requires functional correctness, specified-language compliance and necessary build/call integration together. Passing tests alone is insufficient. The task-behavior-base-reuse-v1 rule remains binding: reuse unchanged Base capabilities and libraries symmetrically; new substantive behavior must be implemented in {language}; necessary original-language interfaces/wrappers/build integration are allowed.
Use the SAME existing single fenced shell-action and exact submission protocol. Do not emit a separate response format. Use shell actions to create/update ONE JSON file at {CONTROL_PATH}, outside the repository. It is development control material, not candidate source. Create its parent directory yourself. No credentials, gold or official added tests belong there.
The JSON must have exactly these top-level keys: language, stage, design, state, review. language must be exactly "{language}"; stage must be Design, Implement or Review. design must contain exactly these nonempty string fields: {', '.join(DESIGN_FIELDS)}. state must contain exactly these nonempty string fields: {', '.join(STATE_FIELDS)} (use "none" when appropriate). review is null until Review, then must contain exactly these nonempty string fields: {', '.join(REVIEW_FIELDS)}. The entire file is limited to {max_chars} characters; overlong records are rejected, not truncated. Fixed task facts cannot be overridden through this file.
Begin in Design. You may browse source, tools and build information before planning. Before ANY task implementation modification, save a complete Design record in a separate action. Only after acceptance, update stage to Implement in a separate action, then implement. Research-only temporary reproductions are allowed but must not bypass this rule. The runner checks structure/language/stage, not design correctness; it cannot reliably classify arbitrary shell writes. You must respect the edit boundary yourself.
In Implement, keep completed work, discoveries/blockers and next step current. Plans are unverified Agent self-reports, not proof of completed implementation. Before changing core responsibilities, interface or build route, update the design in a separate action and explain why in design_revision_reason. Never change the specified language or fixed constraints. Routine edits/tests do not require long plans.
Before submitting, save stage Review with files/functions for added behavior, actual specified-language responsibilities, build/call integration, performed verification and unresolved issues. Inspect the final diff; if requirements are unmet, continue within the SAME remaining budget. Updating a design after Review requires returning to Implement and a fresh Review. Submission without an accepted Review is blocked with procedural feedback. Review is only your declaration, not independent language approval or official test success.
All exploration, state updates, feedback and requests use the original shared token/time/format limits. No extra planning model or budget exists. The original issue remains authoritative. Only one current bounded self-report is supplied on each request; old versions remain in local evidence.
'''


class WorkRecord:
    def __init__(self, language, evidence_dir, read, redact=lambda x: x, max_chars=8000, fixed=None):
        if not isinstance(max_chars, int) or isinstance(max_chars, bool) or not 1000 <= max_chars <= 32000:
            raise ValueError('workflow max_characters must be an integer in [1000, 32000]')
        self.language, self.read, self.redact, self.max_chars = language, read, redact, max_chars
        self.fixed = fixed or {}
        self.directory = Path(evidence_dir)
        self.directory.mkdir(parents=True, exist_ok=False)
        self.current = None
        self.version = 0
        self.events = []
        self.feedback = 'No design record saved. Current phase: Design. Browse, then save the required Design JSON before entering Implement.'
        self.last_raw = None
        self.valid = False

    def validate(self, value):
        if not isinstance(value, dict) or set(value) != {'language', 'stage', 'design', 'state', 'review'}:
            raise ValueError('expected exactly language, stage, design, state, review; immutable facts cannot be supplied')
        if value['language'] != self.language:
            raise ValueError('specified language is immutable: expected ' + self.language)
        stage = value['stage']
        if stage not in ('Design', 'Implement', 'Review'):
            raise ValueError('invalid stage')
        for name, fields in [('design', DESIGN_FIELDS), ('state', STATE_FIELDS)]:
            obj = value[name]
            if not isinstance(obj, dict) or set(obj) != set(fields) or not all(isinstance(obj[k], str) and obj[k].strip() for k in fields):
                raise ValueError(name + ' requires nonempty string fields: ' + ', '.join(fields))
        prior = self.current
        if prior is None and stage != 'Design':
            raise ValueError('save a complete Design record before entering Implement or Review')
        if prior and prior['stage'] == 'Design' and stage == 'Review':
            raise ValueError('enter Implement before Review')
        # Design may be refined while still exploring; post-Design revisions
        # retain the existing reason, Implement and fresh-Review requirements.
        if prior and prior['design'] != value['design'] and not (prior['stage'] == stage == 'Design'):
            reason = value['state']['design_revision_reason'].strip()
            if reason.lower() in ('none', 'n/a'):
                raise ValueError('design revision requires an explicit reason')
            if stage != 'Implement':
                raise ValueError('design revisions must enter Implement; a fresh Review is required')
        if stage == 'Review':
            obj = value['review']
            if not isinstance(obj, dict) or set(obj) != set(REVIEW_FIELDS) or not all(isinstance(obj[k], str) and obj[k].strip() for k in REVIEW_FIELDS):
                raise ValueError('Review requires nonempty string fields: ' + ', '.join(REVIEW_FIELDS))
        elif value['review'] is not None:
            raise ValueError('review must be null outside Review')
        return value

    def refresh(self, request_index):
        # Always inspect the live file before requests/submission. An invalid or
        # missing replacement never silently reuses an old approved Review.
        try:
            raw = self.redact(self.read(self.max_chars))
            if not isinstance(raw, str):
                raise ValueError('control reader did not return text')
            if len(raw) > self.max_chars:
                raise ValueError(f'control JSON exceeds {self.max_chars} characters; shorten it')
            value = self.validate(json.loads(raw))
            error = None
        except InterruptAgentFlow:
            raise
        except Exception as exc:
            raw = locals().get('raw', None)
            value = None
            error = self.redact(type(exc).__name__ + ': ' + str(exc))
        self.valid = error is None
        signature = (raw, error)
        if signature != self.last_raw:
            self.version += 1
            event = {'version': self.version, 'request_index': request_index, 'accepted': self.valid, 'error': error,
                     'raw': raw, 'agent_self_report_unverified': True}
            # Exclusive writes: no historical snapshot can be replaced.
            path = self.directory / f'state-{self.version:04d}.json'
            try:
                with path.open('x') as f:
                    json.dump(event, f, ensure_ascii=False, indent=2)
            except Exception as exc:
                self.valid = False
                self.feedback = 'Work-record evidence persistence failed: ' + type(exc).__name__ + ': ' + str(exc)
                self.events.append({'version': self.version, 'request_index': request_index, 'error': self.feedback})
                raise RuntimeError(self.feedback) from exc
            self.events.append({k: v for k, v in event.items() if k != 'raw'})
            self.last_raw = signature
        if self.valid:
            self.current = value
            self.feedback = 'Accepted structural work record; content remains unverified.'
        else:
            self.feedback = 'Work-record rejected: ' + str(error) + '. Fix the JSON; do not enter implementation or submit using an invalid record.'

    def block(self):
        return MARKER + '\n' + json.dumps({
            'workflow_version': VERSION, 'fixed_language': self.language,
            'fixed_rule': 'task-behavior-base-reuse-v1',
            'completion': 'functional correctness AND specified-language substantive implementation AND necessary build/call integration; self-review is not verification',
            'fixed_limits_and_protections': self.fixed,
            'record_version': self.version, 'current_phase': self.current['stage'] if self.current and self.valid else 'Design / record invalid or missing',
            'agent_self_report_unverified': self.current if self.valid else None,
            'procedural_feedback': self.feedback}, ensure_ascii=False) + '\n[/CURRENT_AGENT_WORK_RECORD]'

    def serialize(self):
        return {'version': VERSION, 'control_path': CONTROL_PATH, 'max_characters': self.max_chars,
                'record_version': self.version, 'current': self.current, 'valid': self.valid,
                'feedback': self.feedback, 'events': self.events, 'language_compliance_status': 'not_reviewed'}


def container_reader(env):
    def read(max_chars):
        # Bounded bytes before decoding; UTF-8 maximum four bytes/character.
        seconds = env.config.command_timeout_seconds
        if env.deadline:
            seconds = env.deadline.timeout(seconds)
        proc = subprocess.run(['docker', 'exec', env.config.container_id, '/bin/bash', '-c',
                               f'test ! -L /tmp/mini-swe-agent-control && test ! -L {CONTROL_PATH} && test -f {CONTROL_PATH} || exit 44; head -c {max_chars * 4 + 1} {CONTROL_PATH}'],
                              capture_output=True, timeout=seconds)
        if env.deadline:
            env.deadline.remaining()
        if proc.returncode != 0:
            raise ValueError('control file missing or unreadable (reader returncode ' + str(proc.returncode) + ')')
        return proc.stdout.decode('utf-8', errors='strict')
    return read


class DesignStateAgent(DefaultAgent):
    def __init__(self, *args, work_record, **kwargs):
        super().__init__(*args, **kwargs)
        self.work_record = work_record
        self.injections = []

    def query(self):
        self.work_record.refresh(self.n_calls + 1)
        # Transient one-current-version message. Never append it to normal
        # history; the original issue and ordinary tool observations persist.
        original = self.messages
        block = self.work_record.block()
        self.messages = original + [self.model.format_message(role='user', content=block)]
        self.injections.append({'logical_request_index': self.n_calls + 1, 'state_version': self.work_record.version,
                                'characters': len(block), 'sha256': hashlib.sha256(block.encode()).hexdigest()})
        try:
            message = super().query()
        finally:
            self.messages = original
        self.add_messages(message)
        return message

    def execute_actions(self, message):
        # Text protocol has one action. No heuristic classifies arbitrary shell
        # edits. Exact submit is the enforceable final-stage boundary.
        for action in message.get('extra', {}).get('actions', []):
            if action.get('command', '').strip() == SUBMIT_COMMAND:
                self.work_record.refresh(self.n_calls)
                if not (self.work_record.valid and self.work_record.current['stage'] == 'Review'):
                    return self.add_messages(self.model.format_message(role='user', content='Submission blocked: save an accepted Review record first. ' + self.work_record.feedback))
        return super().execute_actions(message)

    def serialize(self, *extra_dicts):
        return super().serialize({'explicit_design_state': self.work_record.serialize(), 'state_injections': self.injections}, *extra_dicts)
