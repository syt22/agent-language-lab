#!/usr/bin/env python3
"""Run pinned mini-SWE-agent against a pre-created workspace container."""
import argparse,datetime,hashlib,json,os,re,shutil,subprocess,sys,time,traceback
from pathlib import Path
import yaml
from minisweagent.agents.default import DefaultAgent
from minisweagent.exceptions import InterruptAgentFlow
from agent_deadline import AgentDeadline
from agent_environment import ContainerEnvironment
from agent_models import MockTextModel,UsageTextModel,token_totals
from workspace_runner import ROOT,call,create,export_patch,evaluate,load_task,owned,run_path,sha,token,write,preserve_export_failure
FRAMEWORK_VERSION='2.4.6';FRAMEWORK_COMMIT='a83fcae82d2a08f0ee0c688f9d137b3566c097f8'
PROMPT_VERSION='0.6.1-legacy-canonical-fence-v1'
CANONICAL_ENTRY='scripts/run_agent.py'
SYSTEM='''You are a software engineer working only in the provided repository.

For every response, return exactly one shell action and no surrounding prose, using this format (ordinary commands may use three backticks):
```mswea_bash_command
<one shell command>
```
The action parser accepts exactly one block tagged mswea_bash_command. Opening and closing fences must be on separate lines with exactly the same number of backticks (at least three). The outer fence must be longer than every backtick run of length three or more inside the command. For a here-doc containing triple-backtick Markdown, use four or more backticks for the outer action fence. Preserve the command body and its Shell terminators. No non-whitespace text may follow the closing fence. Multiple independent action blocks, conflicting fence lengths, or missing outer closing fences are format errors; no partial command is executed.

To submit, use one separate final action whose entire command is:
```mswea_bash_command
echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT
```
Do not combine submission with tests or other commands. The environment recognizes submission only for that exact command and its matching successful output.

Do not access external networks or credentials. Do not edit tests or use external/gold solutions. Inspect the issue and Base checkout, make a focused source change, run the provided relevant checks when practical, then submit.'''
NATIVE_SYSTEM='''You are a software engineer working only in the provided repository.
Use the bash tool to execute shell commands. Each action runs in a fresh shell. To submit, make a separate bash tool call whose entire command is `echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT`. Do not combine submission with other commands.
Do not access external networks or credentials. Do not edit tests or use external/gold solutions. Inspect the issue and Base checkout, make a focused source change, run the provided relevant checks when practical, then submit.'''
INSTANCE='''Task: {{ task }}
Repository: {{ repository_path }}

{{ task_environment }}

The final evaluation uses a fresh container from the same pinned image and receives the exported candidate source, dependency declarations/lock files, and necessary build configuration. It does not inherit temporary libraries or other build artifacts created only in the development container. Any new-language generation, linking, or loading steps must be connected to the project build entry; a manual build that succeeds during development is not by itself a reproducible delivered change. Toolchains and declared offline dependencies are supplied only as stated by the environment; network access is disabled and uncached dependencies may be unavailable.

Work from the Base checkout. Each shell action starts in the repository directory in a fresh shell; filesystem changes persist between actions, while shell variables and shell-local state do not. The task container has no network access. Commands are limited to {{ command_timeout_seconds }} seconds.

The only task material is the issue description. Gold patches, official added test patches/lists, screening analysis, reference solutions, and language recommendations are withheld. Do not submit a patch body; use the separate submission action described in the system instructions.'''

LANGUAGE_GATE_NOTICE = '''This run enables submission-language-gate-v1 for jq. Before submission, a local necessary-source check will inspect changed task source for the preassigned language. It may reject obvious absence of such source or return unknown; allow does not establish language compliance. Final language compliance is independently reviewed.'''

SELF_ANALYSIS_VERSION = 'self-analysis-c-v1'
SELF_ANALYSIS_PROMPT_VERSION = '0.8.1-self-analysis-c-fence-v1'
SELF_ANALYSIS_CONTROL_PATH = '/tmp/mini-swe-agent-control-c/analysis.md'
SELF_ANALYSIS_PROMPT = '''Optional workflow self-analysis-c-v1 is enabled for this run. Keep the original Issue, environment facts, and fixed implementation-language requirement authoritative; this analysis cannot change them. This is an Agent work record, not verified truth.

First inspect the Issue and Base source/build/dependency information. Before the first task implementation edit, save an initial Markdown analysis to {control_path} outside the repository. Address: (1) behavior added or changed relative to Base, separating existing and new behavior; (2) relevant source files/functions, call/data flow, state and side effects, and evidence versus assumptions/unknowns; (3) concrete responsibilities of the specified language and original language, and why this respects the fixed language rule; (4) intended edit areas, build/call integration, validation, assumptions and risks. Do not assume a fixed function form, FFI signature, or build tool. Do not write a solution for the Agent.

After each completed shell action and before the next request, the runner snapshots a changed analysis file with request/action identity and the then-observable candidate diff identity. Keep the initial version intact. Record a substantive later design change and why it changed (new finding, prior mistaken assumption, revised allocation and reason); ordinary implementation progress need not update the analysis. Before submitting, write a short final comparison: what followed the analysis, what was revised and why, what remains incomplete. These records are self-reports and are not a submission gate.

The runner cannot reliably tell whether arbitrary shell commands modify task implementation. If edits precede the initial analysis, the runner records the observed candidate state; the researcher will determine from command history whether analysis preceded edits. Missing, incomplete, unreadable or oversized analysis is recorded as such; do not claim it was saved. You may read the analysis in a later shell action; the runner does not append or inject the full analysis on every request. Control records are outside the repository and must not be copied into the candidate patch. Existing submission semantics, one-action protocol, language rule, budget, and protections remain unchanged.'''

def validate_self_analysis_config(*, enabled, canonical_a, workflow_mode, gate_enabled,
                                  version, max_chars, language, action_mode):
    if not enabled:return
    if not canonical_a or workflow_mode!='legacy' or gate_enabled:
        raise ValueError('self-analysis-c-v1 requires canonical A legacy mode with submission-language gate disabled')
    if version!='self-analysis-c-v1':raise ValueError('unsupported self-analysis workflow version')
    if not isinstance(max_chars,int) or isinstance(max_chars,bool) or not 1000<=max_chars<=32000:
        raise ValueError('self-analysis max_characters must be an integer in [1000, 32000]')
    if not language:raise ValueError('canonical C profile requires an explicit implementation language')
    if action_mode!='text':raise ValueError('self-analysis-c-v1 requires text actions and an explicit implementation language')

TASK_ENVIRONMENTS={
    'uutils__coreutils-6377':'Environment: repository `/testbed`; Rust toolchain and Cargo are present, and the image has a verified C compiler. Shell tools observed available include `bash`, `grep`, `find`, `sed`, and `awk`. No network. Existing relevant test entry: `cargo test test_env --no-fail-fast` (the isolated Base/Gold baseline used this entry).',
    'caddyserver__caddy-6051':'Environment: repository `/testbed`; Go toolchain is present. Shell tools observed available include `bash`, `grep`, `find`, `sed`, and `awk`; `python3` is absent in this image. No network. Existing relevant test entry: `go test -v ./caddyconfig/caddyfile`.',
    'google__gson-2024':'Environment: repository `/testbed`; Java/javac 11.0.30 at `/opt/java/openjdk/bin/java` and `/opt/java/openjdk/bin/javac`, Maven 3.9.12 at `/usr/bin/mvn`, and Kotlin 1.6.21 at `/opt/kotlin-1.6.21/bin/kotlinc`. Kotlin stdlib is `/opt/kotlin-1.6.21/lib/kotlin-stdlib-1.6.21.jar`; companion runtime jars are `kotlin-stdlib-common-1.6.21.jar` and `annotations-13.0.jar` in the same directory. For generic standalone compilation use `kotlinc <source.kt> -jvm-target 1.6 -d <output-dir>`; Java launch syntax is `java -cp <classes>:<runtime-jars> <main-class>` (colon-separated paths). Fixed `org.jetbrains.kotlin:kotlin-maven-plugin:1.6.21` and dependencies used for project compilation are available offline in `/root/.m2/repository`; unrelated plugins/dependencies are not guaranteed cached. Project source/target is 1.6 with a separate module-info compilation using release 9; preserve these requirements. Kotlin JVM target 1.6 was verified through the existing Maven project lifecycle and Java invocation, including clean recompilation; it emits a deprecation warning. No Kotlin integration is pre-applied to the Base POM: implement the required build/interface changes yourself. Verified Surefire caches and mvnd are present. `python3` is absent; shell editing tools include sed and awk. No network or downloads; do not invoke Gradle or attempt a download. Existing relevant test entry: `mvn -o -pl gson -Dtest=FieldNamingPolicyTest,NamingPolicyTest,FieldNamingTest test`.',
    'axios__axios-5316':'Environment: repository `/testbed`; Node 20.20.2 `/usr/bin/node`, npm 10.8.2 `/usr/bin/npm`; TypeScript 4.8.4 via `node node_modules/typescript/bin/tsc`. Existing node_modules and fixed formdata-node 5.0.0 dependency cache are local. Existing build entry `npm run build`; existing development test entry `npx --no-install mocha test/unit/adapters/http.js -R tap`. For generic TypeScript compilation: `node node_modules/typescript/bin/tsc <file.ts> --target ES2017 --module ES2020 --skipLibCheck --outDir <dir>`. Preserve project module/target conventions. No downloads or dependency upgrades. No network. Shell editing tools include bash, sed and awk.',
    'fluent__fluentd-3641':'Environment: repository `/testbed`; Ruby 3.3.8 `/usr/local/bin/ruby`, Bundler `/usr/local/bin/bundle`, GCC 12.2.0 `/usr/bin/gcc` and make `/usr/bin/make`; Ruby headers `/usr/local/include/ruby-3.3.0`. Gems cached in `/usr/local/bundle`. Existing build entry `bundle exec rake`; existing development test entry `bundle exec ruby test/test_supervisor.rb -v`. Standard Ruby mkmf and the existing Rake lifecycle are available for native builds; no task-specific integration is preinstalled. No gem downloads. No network. Shell editing tools include bash, sed and awk.',
    'jqlang__jq-2919':'Environment: repository `/testbed`; GCC 11.4.0 `/usr/bin/gcc`; Rust 1.81.0 `/opt/rust-1.81.0/bin/rustc`, Cargo 1.81.0 `/opt/rust-1.81.0/bin/cargo`. No additional Rust crates are guaranteed cached; rustc can compile dependency-free code offline, e.g. `rustc --crate-type staticlib <file.rs> -o <archive.a>`. Existing Autotools/make entry: `autoreconf -fi && ./configure --with-oniguruma=builtin && make -j4`; existing tests `make check`. Oniguruma submodule is populated at its recorded commit; inherited generated helper-file changes are part of this environment, not task edits. Preserve project C compatibility and submodule identity. No network or fetching crates/submodules. No network. Shell editing tools include bash, sed and awk.',
    'sharkdp__bat-1892':'Environment: repository `/testbed`; Rust/Cargo 1.81.0 at `/usr/local/cargo/bin/rustc` and `/usr/local/cargo/bin/cargo`, GCC 12.2.0 `/usr/bin/cc`, ar `/usr/bin/ar`. Existing Cargo registry/cache in `/usr/local/cargo`; project dependencies are cached. Existing build `cargo build --offline`; development integration tests `cargo test --offline --package bat --test integration_tests`. Cargo build.rs and native archive tooling are available; integration changes are yours to implement. Preserve existing Cargo dependency versions. No downloads. No network. Shell editing tools include bash, sed and awk.',
    'facebook__docusaurus-9183':'Environment: repository `/testbed`; Node 20.20.2 `/usr/bin/node`, Yarn 1.22.22 `/usr/bin/yarn`, TypeScript 5.0.4 at `node_modules/typescript/bin/tsc`. Existing node_modules/workspace dependencies are local. Existing project build `yarn --offline workspace @docusaurus/theme-classic build`; development tests `yarn --offline test packages/docusaurus-theme-classic/src/__tests__/options.test.ts --verbose`. Existing build includes tsc and untyped-file handling; preserve project tsconfig/module compatibility. Inherited package.json dependency metadata differs from Git Base and is an exact registered environment baseline; do not treat it as your implementation. No downloads. No network. Shell editing tools include bash, sed and awk.',
    'preactjs__preact-4152':'Environment: repository `/testbed`; Node 20.20.2 `/usr/bin/node`, npm 10.8.2 `/usr/bin/npm`, TypeScript 4.9.5 via `node node_modules/typescript/bin/tsc`. Existing node_modules includes microbundle, Karma and local browser. Existing build `npm run build:core`; development browser tests `COVERAGE=false BABEL_NO_MODULES=true npx --no-install karma start karma.conf.js --single-run --grep="test/browser/components.test.js"`. Existing microbundle accepts explicitly named .ts imports; preserve project module/target conventions. No downloads; do not update the outdated Browserslist database. No network. Shell editing tools include bash, sed and awk.',
    'rubocop__rubocop-13653':'Environment: repository `/testbed`; Ruby 3.3.8 `/usr/local/bin/ruby`, Bundler `/usr/local/bin/bundle`, Python 3.11.2 `/usr/bin/python3`; local gems in `/usr/local/bundle`, standard Python library available, additional Python packages not guaranteed. Existing project entry `bundle exec rake`; development tests `bundle exec rspec spec/rubocop/cop/style/access_modifier_declarations_spec.rb`. Ruby Open3 subprocess and Python CLI are available; no integration is pre-applied. Preserve Ruby/project dependency versions; no gem/pip downloads. No network. Shell editing tools include bash, sed and awk.',
}

LANGUAGE_TEMPLATE_VERSION='task-behavior-base-reuse-v1'
LANGUAGE_PROMPT_VERSION='0.6.1-legacy-emphasis-delivery-fence-v1'
LANGUAGE_PREFIX='The pre-specified implementation language for this run is {language}.\nCompletion requires BOTH functional correctness and compliance with the specified implementation language. Passing tests does not replace the language requirement.\nThe substantive implementation of behavior added or changed relative to Base must be in {language}. Both native and alternative language conditions may reuse unchanged Base capabilities and standard libraries. The original language may provide necessary interfaces, wrappers, and build integration. Do not newly implement the core behavior in the original language and treat the task as complete when that is not the specified language.'
LANGUAGE_SELF_CHECK='Before submitting, inspect the final diff and record which files and functions contain the substantive implementation of the newly added or changed behavior. Confirm that their actual implementation language matches the pre-specified language, {language}, and that the necessary build and call integration exists. If you find a mismatch, continue correcting it within the remaining budget; passing tests alone does not mean all requirements are complete. You may record this self-check in existing text replies or shell-command output, while continuing to obey the existing one-action response format. Keep the final submission action separate and exactly as described in the system instructions.'
LANGUAGE_TEMPLATE="""For this run, implement in {language} the substantive combination, decisions, or algorithms for the behavior added or changed by the issue relative to Base. You may reuse unchanged Base capabilities and standard libraries in any language; you do not need to rewrite them. Necessary interfaces, wrappers, calls, and build integration may use the original language. Merely adding declarations or forwarding the new core implementation to code newly written in another language does not satisfy this requirement. Complete the necessary build and integration changes yourself."""

def language_condition(task, requested=None):
    language=None
    if requested is not None:
        language=next((x for x in task['candidate_languages'] if x.casefold()==requested.strip().casefold()),None)
        if language is None:
            raise ValueError('implementation language must be one of: '+', '.join(task['candidate_languages']))
    template=INSTANCE if language is None else INSTANCE+'\n\n'+LANGUAGE_TEMPLATE.format(language=language)
    material={'version':PROMPT_VERSION,'system':SYSTEM,'instance':INSTANCE,'task_environments':TASK_ENVIRONMENTS}
    if language:
        material.update(version=LANGUAGE_PROMPT_VERSION,instance=template,language_condition_template_version=LANGUAGE_TEMPLATE_VERSION)
    identity={
        'experiment_mode':'specified_language' if language else 'ordinary_development',
        'requested_implementation_language':language,
        'language_condition_template_version':LANGUAGE_TEMPLATE_VERSION if language else None,
        'language_condition_template_sha256':hashlib.sha256(LANGUAGE_TEMPLATE.encode()).hexdigest() if language else None,
        'language_compliance_status':'not_reviewed',
        'prompt_version':LANGUAGE_PROMPT_VERSION if language else PROMPT_VERSION,
        'prompt_sha256':hashlib.sha256(json.dumps(material,sort_keys=True,ensure_ascii=False).encode()).hexdigest(),
    }
    return template,identity

class Counts:
    def __init__(self):self.n=0;self.total=0;self.known=True;self.records=[]
    def add(self,records):
        self.records=list(records);self.n=len(records);vals=[r.get('total_tokens') for r in records]
        self.known=all(isinstance(x,int) for x in vals);self.total=sum(vals) if self.known else None

def safe_provider_config(path,mode):
    c=yaml.safe_load(Path(path).read_text()) or {};required=('provider','base_url','api_mode','model')
    missing=[x for x in required if not str(c.get(x,'')).strip()]
    if mode=='real' and missing:raise ValueError('model configuration incomplete: '+', '.join(missing))
    if mode=='real' and c['api_mode']!='chat_completions':raise ValueError('mini-SWE-agent v2.4.6 LiteLLM model adapter supports chat_completions only')
    return c

def read_api_key(provider):
    from pathlib import Path
    env_name=provider.get('api_key_env','LAB_API_KEY')
    if os.environ.get(env_name):return os.environ[env_name]
    filename=os.environ.get('LAB_API_KEY_FILE') or provider.get('api_key_file')
    if not filename:raise ValueError('set LAB_API_KEY or LAB_API_KEY_FILE outside repository')
    p=Path(filename).expanduser()
    if not p.is_file():raise ValueError('configured API key file is missing')
    if os.name!='nt' and p.stat().st_mode&0o077:raise ValueError('API key file permissions must be 600')
    value=p.read_text().strip()
    if not value:raise ValueError('configured API key file is empty')
    return value

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-dir',required=True);ap.add_argument('--instance-id',required=True);ap.add_argument('--agent-config',default='config/agent.mock.yaml');g=ap.add_mutually_exclusive_group();g.add_argument('--mock',action='store_true');g.add_argument('--real',action='store_true');ap.add_argument('--allow-real-model',action='store_true');ap.add_argument('--runtime-policy');ap.add_argument('--implementation-language');ap.add_argument('--action-mode',choices=('text','native'),default='text');args=ap.parse_args()
    mode='real' if args.real else 'mock'
    if mode=='real' and not args.allow_real_model:raise ValueError('real mode requires explicit --allow-real-model')
    task,image=load_task(args.instance_id)
    instance_template,condition=language_condition(task,args.implementation_language)
    system=SYSTEM if args.action_mode=='text' else NATIVE_SYSTEM
    if args.action_mode=='native':
        condition['prompt_version']='0.4.0-language-1.0.0-native-calibration-v1'
        condition['prompt_sha256']=hashlib.sha256(json.dumps({'system':system,'instance':instance_template,'environment':TASK_ENVIRONMENTS[task['instance_id']]},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    condition['action_mode']=args.action_mode
    config=safe_provider_config(args.agent_config,mode);limits=config.get('limits',{});agent_cfg=config.get('agent',{})
    runtime_identity=None
    if args.runtime_policy:
        from agent_runtime_policy import apply_policy
        config,runtime_identity=apply_policy(config,args.agent_config,args.runtime_policy)
        limits=config.get('limits',{});agent_cfg=config.get('agent',{})
    workflow=config.get('workflow',{})
    workflow_mode=workflow.get('mode','legacy')
    if workflow_mode not in ('legacy','explicit-design-state-v1'):raise ValueError('unknown workflow mode')
    canonical_a=config.get('entry_profile')=='legacy-canonical-v1'
    gate_cfg=config.get('submission_language_gate',{}) or {}
    gate_enabled=bool(gate_cfg.get('enabled',False))
    self_analysis_cfg=config.get('self_analysis',{}) or {}
    self_analysis_enabled=bool(self_analysis_cfg.get('enabled',False))
    validate_self_analysis_config(enabled=self_analysis_enabled,canonical_a=canonical_a,workflow_mode=workflow_mode,
        gate_enabled=gate_enabled,version=self_analysis_cfg.get('version'),max_chars=self_analysis_cfg.get('max_characters',12000),
        language=condition['requested_implementation_language'],action_mode=args.action_mode)
    if gate_enabled and (not canonical_a or workflow_mode!='legacy' or args.action_mode!='text'):
        raise ValueError('submission-language-gate-v1 requires canonical A legacy text mode')
    if gate_enabled and gate_cfg.get('rule_version')!='jq-source-evidence-v1':
        raise ValueError('unsupported submission-language-gate rule version')
    if gate_enabled and not __import__('submission_language_gate').supported(task['instance_id'],condition.get('requested_implementation_language')):
        raise ValueError('submission-language-gate-v1 supports only jq C/Rust; refusing silent fallback')
    if canonical_a and (args.action_mode!='text' or not condition['requested_implementation_language'] or workflow_mode!='legacy'):
        raise ValueError('canonical A profile requires explicit language, legacy workflow and text actions')
    if gate_enabled:condition['prompt_version']='0.7.1-submission-language-gate-fence-v1'
    run=run_path(args.run_dir);case=run/task['instance_id'];case.mkdir(parents=True,exist_ok=True)
    result_path=case/'agent_result.json';traj=case/'trajectory.json'
    if condition['requested_implementation_language'] and (canonical_a or workflow_mode!='legacy'):
        lang=condition['requested_implementation_language']
        instance_template=LANGUAGE_PREFIX.format(language=lang)+'\n\n'+instance_template+'\n\n'+LANGUAGE_SELF_CHECK.format(language=lang)
        if gate_enabled:instance_template+='\n\n'+LANGUAGE_GATE_NOTICE
        condition['prompt_version']='0.7.1-submission-language-gate-fence-v1' if gate_enabled else LANGUAGE_PROMPT_VERSION
        condition['prompt_sha256']=hashlib.sha256(json.dumps({'version':condition['prompt_version'],'system':system,'instance':instance_template,'environment':TASK_ENVIRONMENTS[task['instance_id']]},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    if workflow_mode!='legacy':
        from agent_workflow import VERSION,workflow_prompt
        if args.action_mode!='text' or not condition['requested_implementation_language']:
            raise ValueError('explicit design workflow requires text mode and specified language')
        instance_template+=workflow_prompt(condition['requested_implementation_language'],workflow.get('max_characters',8000))
        condition.update(workflow_version=VERSION,prompt_version='0.6.1-explicit-design-state-canonical-fence-v1',prompt_sha256=hashlib.sha256(json.dumps({'system':system,'instance':instance_template,'environment':TASK_ENVIRONMENTS[task['instance_id']]},sort_keys=True,ensure_ascii=False).encode()).hexdigest())
    if self_analysis_enabled:
        instance_template+='\n\n'+SELF_ANALYSIS_PROMPT.format(control_path=SELF_ANALYSIS_CONTROL_PATH)
        condition.update(workflow_version=SELF_ANALYSIS_VERSION,prompt_version=SELF_ANALYSIS_PROMPT_VERSION,
                         experiment_mode=SELF_ANALYSIS_VERSION,
                         self_analysis_max_characters=self_analysis_cfg.get('max_characters',12000),
                         prompt_sha256=hashlib.sha256(json.dumps({'version':SELF_ANALYSIS_PROMPT_VERSION,'system':system,'instance':instance_template,'environment':TASK_ENVIRONMENTS[task['instance_id']]},sort_keys=True,ensure_ascii=False).encode()).hexdigest())
    existing=run/task['instance_id']
    if any((existing/n).exists() for n in ('agent_result.json','trajectory.json','workspace.json')) or any(existing.iterdir()):raise FileExistsError('run/task already has artifacts; use a new explicit run directory')
    step_limit=limits.get('max_steps',6)
    if not isinstance(step_limit,int) or isinstance(step_limit,bool) or step_limit<0:
        raise ValueError('max_steps must be a nonnegative integer; 0 disables the step limit')
    step_settings={'step_limit_enabled':step_limit>0,'effective_step_limit':step_limit}
    issue=Path(task['sources']['problem_statement']['path']).read_text()
    workspace_cid=None;agent=None;trajectory=None;stop='infrastructure_error';error=None;start=time.monotonic();mock_records=[];real_model=None
    # Persist a credential-free config snapshot before any container/API work.
    prompt_material={'version':condition.get('prompt_version',PROMPT_VERSION),'system':system,'instance':instance_template,'environment':TASK_ENVIRONMENTS[task['instance_id']]}
    prompt_hash=hashlib.sha256(json.dumps(prompt_material,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    config_material={'framework':'mini-swe-agent','version':FRAMEWORK_VERSION,'commit':FRAMEWORK_COMMIT,'mode':mode,'prompt_version':condition.get('prompt_version',PROMPT_VERSION),'prompt_sha256':prompt_hash,'provider':{k:config.get(k,'') for k in ('provider','base_url','api_mode','model')},'api_key_file_configured':bool(config.get('api_key_file')),'limits':limits,'agent':agent_cfg,'config_sha256':sha(args.agent_config),'image_id':image}
    config_material.update(condition);config_material.update(step_settings)
    config_material['workflow']=workflow
    config_material['self_analysis']=self_analysis_cfg
    from jinja2 import Template
    rendered_initial=[{'role':'system','content':Template(system).render()},
                      {'role':'user','content':Template(instance_template).render(task=issue,repository_path=task['container_repository_path'],task_environment=TASK_ENVIRONMENTS[task['instance_id']],command_timeout_seconds=limits.get('command_timeout_seconds',60))}]
    def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    code_files=['scripts/agent_text_actions.py','scripts/run_agent.py','scripts/agent_models.py','scripts/agent_environment.py','scripts/agent_deadline.py','scripts/workspace_runner.py','scripts/run_baselines.py','scripts/agent_workflow.py','scripts/submission_language_gate.py']
    if self_analysis_enabled:code_files.append('scripts/agent_self_analysis.py')
    if runtime_identity:code_files.append('scripts/agent_runtime_policy.py')
    execution_identity={'canonical_entry':CANONICAL_ENTRY,'entry_profile':config.get('entry_profile','explicit-config'),
        'config_path':str(Path(args.agent_config).resolve()),
        'prompt_version':condition.get('prompt_version'),
        'config_sha256':sha(args.agent_config),
        'task_registry_sha256':sha(ROOT/'config/tasks.json'),'image_registry_sha256':sha(ROOT/'config/experiment_images.json'),
        'workflow_mode':workflow_mode,'action_mode':args.action_mode,
        'text_action_protocol':{'version':'text-action-fence-v1','parser_sha256':sha(ROOT/'scripts/agent_text_actions.py'),'system_instructions_sha256':digest(system)} if args.action_mode=='text' else None,
        'self_analysis':{'enabled':self_analysis_enabled,'version':self_analysis_cfg.get('version') if self_analysis_enabled else None,
                         'implementation_sha256':sha(ROOT/'scripts/agent_self_analysis.py') if self_analysis_enabled else None,
                         'control_path':SELF_ANALYSIS_CONTROL_PATH if self_analysis_enabled else None,
                         'max_characters':self_analysis_cfg.get('max_characters',12000) if self_analysis_enabled else None},
        'submission_language_gate':{'enabled':gate_enabled,'rule_version':gate_cfg.get('rule_version') if gate_enabled else None,
                                    'implementation_sha256':sha(ROOT/'scripts/submission_language_gate.py') if gate_enabled else None},
        'code_sha256':{f:sha(ROOT/f) for f in code_files},
        'framework_lock_sha256':sha(ROOT/'config/mini-swe-agent-v2.4.6.lock.txt'),
        'model_configuration':{k:config.get(k) for k in ('provider','base_url','api_mode','model')},
        'generation_settings':{'output_token_limit':agent_cfg.get('output_token_limit',1200),'thinking':config.get('thinking','adapter/provider default (no override)')},
        'template_material_sha256':digest({'system':system,'instance':instance_template,'environment':TASK_ENVIRONMENTS[task['instance_id']]}),
        'template_material_components':{'system':digest(system),'instance':digest(instance_template),'environment':digest(TASK_ENVIRONMENTS[task['instance_id']]),'language_condition':digest({'rule':LANGUAGE_TEMPLATE,'prefix':LANGUAGE_PREFIX,'self_check':LANGUAGE_SELF_CHECK})},
        'system_template_sha256':digest(system),'task_template_sha256':digest(instance_template),
        'environment_description_sha256':digest(TASK_ENVIRONMENTS[task['instance_id']]),
        'language_template_sha256':digest({'rule':LANGUAGE_TEMPLATE,'prefix':LANGUAGE_PREFIX,'self_check':LANGUAGE_SELF_CHECK}),
        'language_rule_version':LANGUAGE_TEMPLATE_VERSION,'completion_rule':'functional correctness AND specified-language substantive implementation AND build/call integration',
        'rendered_initial_messages_sha256':digest(rendered_initial),
        'hash_scope':'canonical JSON UTF-8 sort_keys; prepared snapshots separate, not HTTP capture','issue_sha256':sha(task['sources']['problem_statement']['path']),'official_test_patch_sha256':sha(task['sources']['test_patch']['path']),'gold_patch_sha256':sha(task['sources']['gold_patch']['path']),'test_list_sha256':sha(task['sources']['test_lists']['path']),'task_record_sha256':sha(Path(task['task_material_dir'])/'task_record.json'),
        'image_id':image,'base_commit':task['base_commit'],'task_sources':task['sources'],'task_material_file_sha256':{k:sha(v['path']) for k,v in task['sources'].items() if isinstance(v,dict) and v.get('path') and Path(v['path']).is_file()},'evaluator_file_sha256':{name:sha(Path(task['task_material_dir'])/name) for name in ('test.patch','eval_script.sh','task_record.json')}}
    if runtime_identity:
        execution_identity['runtime_policy']=runtime_identity
        config_material['runtime_policy']=runtime_identity
    config_material['execution_identity']=execution_identity
    write(case/'initial_messages.json',{'messages':rendered_initial,'sha256':execution_identity['rendered_initial_messages_sha256']})
    write(case/'run_config.json',config_material)
    try:
        os.environ['LITELLM_LOCAL_MODEL_COST_MAP']='True'
        workspace_cid=create(task,image,run,'workspace');write(case/'workspace.json',{'container_id':workspace_cid,'image_id':image,'base_commit':task['base_commit'],'network':'none','mounts':[]})
        gate_callback=None
        if gate_enabled:
            from workspace_runner import submission_gate_snapshot
            gate_callback=lambda:submission_gate_snapshot(workspace_cid,task,condition['requested_implementation_language'])
        env_kwargs={'container_id':workspace_cid,'repository_path':task['container_repository_path'],'command_timeout_seconds':limits.get('command_timeout_seconds',60),'output_dir':case/'command_outputs'}
        if gate_enabled:env_kwargs['submission_gate']=gate_callback
        env=ContainerEnvironment(**env_kwargs)
        analysis_recorder=None
        if self_analysis_enabled:
            from agent_self_analysis import AnalysisRecorder,wrap_environment,install_agent_hooks
            analysis_recorder=AnalysisRecorder(env=env,evidence_dir=case/'self_analysis',
                max_chars=self_analysis_cfg.get('max_characters',12000),redact=env.redact)
            wrap_environment(env,analysis_recorder)
        if mode=='mock':
            actions=['cd /testbed && sed -n "1,3p" README.md',"cat > caddyconfig/caddyfile/step4_mock.go <<'EOF'\npackage caddyfile\n\n// unrelated mini-swe-agent integration fixture\nEOF",'cd /testbed && grep -q "unrelated mini-swe-agent integration fixture" caddyconfig/caddyfile/step4_mock.go','echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT']
            usages=[{'prompt_tokens':100,'completion_tokens':25,'total_tokens':125} for _ in actions]
            model=MockTextModel(actions,usages);mock_records=model.records
        else:
            os.environ['LITELLM_LOCAL_MODEL_COST_MAP']='True'
            key=read_api_key(config)
            model_name=config['model'] if '/' in config['model'] else config['provider']+'/'+config['model']
            # Keep retry ownership in the adapter's bounded outer loop.  An
            # explicit request timeout is separate from the shell command
            # timeout, and disabling LiteLLM/SDK retries prevents each outer
            # attempt from silently expanding into another retry tree.
            model=UsageTextModel(api_key=key,max_retries=limits.get('max_retries',2),backoff_seconds=limits.get('retry_backoff_seconds',1),max_total_tokens=limits.get('max_total_tokens',8000),litellm_retries=0,action_mode=args.action_mode,response_dir=case/'model_responses',request_dir=(case/'model_requests' if config.get('entry_profile')=='legacy-canonical-v1' or workflow_mode!='legacy' else None),model_name=model_name,api_base=config['base_url'],max_tokens=config.get('agent',{}).get('output_token_limit',1200),timeout=limits.get('request_timeout_seconds',300),cost_tracking='ignore_errors')
            env.redact=model._redact
            del key;real_model=model
        deadline=AgentDeadline(limits.get('total_runtime_seconds',900))
        model.deadline=env.deadline=deadline
        agent_class=DefaultAgent;workflow_kwargs={}
        if workflow_mode!='legacy':
            from agent_workflow import DesignStateAgent,WorkRecord,container_reader
            agent_class=DesignStateAgent
            workflow_kwargs['work_record']=WorkRecord(condition['requested_implementation_language'],case/'work_records',container_reader(env),redact=env.redact,max_chars=workflow.get('max_characters',8000),fixed={'limits':limits,'network':'none','protections':'no credentials, no test edits, no external/gold solutions; original task and environment remain in initial messages'})
        agent=agent_class(model,env,**workflow_kwargs,system_template=system,instance_template=instance_template,step_limit=step_limit,wall_time_limit_seconds=limits.get('total_runtime_seconds',900),max_consecutive_format_errors=agent_cfg.get('max_consecutive_format_errors',2),cost_limit=0,output_path=traj)
        if analysis_recorder:install_agent_hooks(agent,analysis_recorder)
        if runtime_identity:
            from agent_runtime_policy import install_observer
            install_observer(agent,env,case/'stagnation_events.jsonl',runtime_identity['stagnation'])
        agent.run(task=issue,repository_path=task['container_repository_path'],task_environment=TASK_ENVIRONMENTS[task['instance_id']],command_timeout_seconds=limits.get('command_timeout_seconds',60))
        last=agent.messages[-1] if agent.messages else {};stop=last.get('extra',{}).get('exit_status','unknown_exit')
        if stop=='LimitsExceeded' and step_limit>0 and agent.n_calls>=step_limit:stop='StepLimitExceeded'
    except KeyboardInterrupt:
        stop='interrupted';error='KeyboardInterrupt'
    except Exception as e:
        stop='agent_error';error=type(e).__name__+': '+' '.join(str(e).split())[:1000]
        if mode=='real' and 'key' in locals() and key:error=error.replace(key,'[REDACTED]')
        if agent:
            try:agent.save(traj)
            except Exception as save_error:
                error+='; trajectory_save_error: '+type(save_error).__name__+': '+' '.join(str(save_error).split())[:500]
    finally:
        development_elapsed=round(time.monotonic()-deadline.started,3) if 'deadline' in locals() else None
        if workspace_cid:
            # Capture source edits and the latest trajectory before teardown,
            # including model exceptions and interruptions.
            try:patch=export_patch(workspace_cid,task,image,run)
            except Exception as e:
                patch=None;error=(error+'; ' if error else '')+'export_error: '+type(e).__name__+': '+' '.join(str(e).split())[:500]
                try:
                    diagnostics=preserve_export_failure(workspace_cid,task,run,e)
                    if diagnostics:error+='; export_diagnostic_error: '+'; '.join(diagnostics)[:500]
                except Exception as diagnostic_error:
                    error+='; export_diagnostic_error: '+type(diagnostic_error).__name__+': '+' '.join(str(diagnostic_error).split())[:500]
            try:call(['docker','rm','-f',workspace_cid],check=False)
            except Exception:pass
        else:patch=None
        if agent:
            try:trajectory=agent.save(traj)
            except Exception as e:error=(error+'; ' if error else '')+'trajectory_save_error: '+type(e).__name__
        if mode=='real' and traj.exists() and 'key' in locals() and key:
            try:
                saved=json.loads(traj.read_text())
                def scrub(v):
                    if isinstance(v,str):return v.replace(key,'[REDACTED]')
                    if isinstance(v,list):return [scrub(x) for x in v]
                    if isinstance(v,dict):return {k:scrub(x) for k,x in v.items()}
                    return v
                traj.write_text(json.dumps(scrub(saved),indent=2,ensure_ascii=False)+'\n')
            except Exception as e:error=(error+'; ' if error else '')+'trajectory_redaction_error: '+type(e).__name__
        if mode=='mock' and model if 'model' in locals() else False:
            mock_records=list(getattr(model,'records',[]))
    usage_records=mock_records if mode=='mock' else (real_model.request_records if real_model else [])
    totals=token_totals(usage_records) if mode=='real' else {k:sum(r['usage'][src] for r in usage_records) for k,src in [('input_tokens','prompt_tokens'),('output_tokens','completion_tokens'),('total_tokens','total_tokens')]}|{'reasoning_tokens':None,'cached_input_tokens':None}
    totals['synthetic']=mode=='mock';totals['known']=bool(usage_records) and (all(isinstance(r.get('total_tokens'),int) for r in usage_records) if mode=='real' else all(isinstance(r.get('usage',{}).get('total_tokens'),int) for r in usage_records))
    totals['partial_known']={k:(sum(r[k] for r in usage_records if isinstance(r.get(k),int)) if any(isinstance(r.get(k),int) for r in usage_records) else None) for k in ('input_tokens','output_tokens','total_tokens','reasoning_tokens','cached_input_tokens')} if mode=='real' else None
    evaluated=None
    if patch:
        try:evaluated=evaluate(task,image,run,patch)
        except Exception as e:error=(error+'; ' if error else '')+'evaluation_executor_error: '+type(e).__name__+': '+' '.join(str(e).split())[:600]
    # Framework logical turns are successful assistant model messages; user
    # observations and the terminal exit record are trajectory entries, not
    # model turns. Retries remain separately reported from request records.
    msgcount=sum(m.get('role')=='assistant' for m in agent.messages) if agent else 0
    if mode=='mock' and stop=='Submitted':stop='completed'
    real_request_count=len(usage_records) if mode=='real' else 0
    format_errors=sum(bool(r.get('format_error')) for r in usage_records)
    budget_suppressed=sum(bool(r.get('action_suppressed_by_token_budget')) for r in usage_records)
    valid_actions=sum(len(m.get('extra',{}).get('actions',[])) for m in (agent.messages if agent else []) if m.get('role')=='assistant')
    api_retries=real_model._retries if real_model else 0
    result={'instance_id':task['instance_id'],'mode':mode,'mock_usage_synthetic':mode=='mock','workflow_version':condition.get('workflow_version'),'experiment_mode':condition.get('experiment_mode'),'self_analysis_enabled':self_analysis_enabled,'self_analysis_config':self_analysis_cfg if self_analysis_enabled else None,'framework':{'name':'mini-swe-agent','version':FRAMEWORK_VERSION,'commit':FRAMEWORK_COMMIT,'source':'https://github.com/SWE-agent/mini-swe-agent/tree/v2.4.6'},'prompt_version':condition.get('prompt_version',PROMPT_VERSION),'prompt_sha256':prompt_hash,'status':stop,'error':error,'image_id':image,'base_commit':task['base_commit'],'workspace_container_id':workspace_cid,'workspace_container_removed':not bool(workspace_cid and subprocess.run(['docker','inspect',workspace_cid],capture_output=True).returncode==0),'agent_config_sha256':config_material['config_sha256'],'configured_model':config.get('model') if mode=='real' else 'deterministic-mock','models_returned':sorted({r['returned_model'] for r in usage_records if r.get('returned_model')}),'request_count':len(usage_records),'valid_model_messages':msgcount,'valid_actions':valid_actions,'format_error_count':format_errors,'api_retry_count':api_retries,'budget_suppressed_request_count':budget_suppressed,'format_error_output_count':sum(bool(r.get('format_error_output')) for r in usage_records),'logical_model_turns':msgcount,'retry_count':api_retries,'message_count':len(agent.messages) if agent else 0,'usage':totals,'usage_records':usage_records,'trajectory_path':str(traj) if traj.exists() else None,'trajectory_sha256':sha(traj) if traj.exists() else None,'candidate_patch_path':str(patch) if patch else None,'candidate_patch_sha256':sha(patch) if patch else None,'evaluation':evaluated,'elapsed_seconds':round(time.monotonic()-start,3),'real_model_requests':real_request_count}
    result.update(condition);result.update(step_settings)
    if runtime_identity:
        result['runtime_policy']=runtime_identity
        result['token_limit_enabled']=False
        result['development_elapsed_seconds']=development_elapsed
    result['execution_identity']=execution_identity
    result['prepared_message_snapshots']=[{'path':str(q.relative_to(case)),'sha256':sha(q)} for q in sorted((case/'model_requests').glob('*.json'))]
    result['request_snapshot_errors']=getattr(real_model,'request_snapshot_errors',[])
    if gate_enabled:
        result['submission_language_gate']={'enabled':True,'rule_version':gate_cfg.get('rule_version'),
            'attempts':list(getattr(env,'gate_records',[])) if 'env' in locals() else [],
            'language_compliance_status':'not_reviewed'}
    if agent and workflow_mode!='legacy':result['workflow']=agent.work_record.serialize()
    if self_analysis_enabled:
        result['self_analysis']=(analysis_recorder.serialize() if 'analysis_recorder' in locals() and analysis_recorder else {'enabled':True,'version':SELF_ANALYSIS_VERSION,'initialization_error':error,'max_characters':self_analysis_cfg.get('max_characters',12000),'self_report_unverified':True})
    result['time_budget_scope']='Agent construction through development loop; excludes workspace/model setup, export, independent evaluation and cleanup'
    result['time_budget_suppressed_request_count']=sum(bool(r.get('action_suppressed_by_time_budget')) for r in usage_records)
    write(result_path,result);print(json.dumps({'instance_id':task['instance_id'],'mode':mode,'status':stop,'patch':str(patch) if patch else None,'evaluation':evaluated.get('status') if evaluated else None,'real_model_requests':result['real_model_requests']},indent=2));return 0 if evaluated and evaluated.get('status')=='passed' else 1
if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception as e:print(type(e).__name__+': '+str(e),file=sys.stderr);raise SystemExit(2)
