import json,hashlib,sys,difflib
from pathlib import Path
P=Path('ARCHIVE_PROJECT_ROOT');R=P/'runs/four-task-ac-unlimited-20261208-v1';O=Path(__file__).parent;sys.path.insert(0,str(P/'scripts'))
import run_agent,yaml
from agent_runtime_policy import apply_policy
from workspace_runner import load_task
from run_baselines import evaluation_script
from jinja2 import Template
AC={'A':P/'config/agent.qwen.legacy-canonical-500k-v1.yaml','C':P/'config/agent.qwen.legacy-canonical-self-analysis-c-v1.yaml'}
config={k:yaml.safe_load(p.read_text()) for k,p in AC.items()}; policies={k:apply_policy(config[k],str(AC[k]),str(P/'config/runtime-policy.jq-ac-unlimited-v1.yaml'))[1] for k in AC}
assert not policies['A']['token_limit_enabled'];assert config['A']['workflow']['mode']==config['C']['workflow']['mode']=='legacy';assert config['C']['self_analysis']['enabled'];assert not config['A'].get('self_analysis',{}).get('enabled');assert all(not c.get('submission_language_gate',{}).get('enabled') for c in config.values())
for k in ['provider','model','base_url','api_mode','limits','agent']:assert config['A'][k]==config['C'][k]
tasks=[('jq','jqlang__jq-2919','C','Rust'),('bat','sharkdp__bat-1892','Rust','C'),('coreutils','uutils__coreutils-6377','Rust','C'),('gson','google__gson-2024','Java','Kotlin')]
# Interleave tasks at each of eight balanced within-task positions.
slots=[('A','native',1),('C','native',1),('C','alternative',1),('A','alternative',1),('C','native',2),('A','native',2),('A','alternative',2),('C','alternative',2)]
conditions=[];messages={};identities={};templates={};taskinfo={};files={}
def add(p,scope='frozen input'):
 p=Path(p).resolve();files[str(p)]={'path':str(p),'size':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'scope':scope}
for short,iid,native,alt in tasks:
 t,im=load_task(iid);taskinfo[iid]={'image_id':im,'base_commit':t['base_commit'],'native_language':native,'alternative_language':alt,'environment':run_agent.TASK_ENVIRONMENTS[iid],'task_record':str(Path(t['task_material_dir'])/'task_record.json')}
 for p in [Path(t['task_material_dir'])/n for n in ['problem_statement.md','task_record.json','test.patch','eval_script.sh','gold.patch']]:add(p,'researcher evaluator only' if p.name=='gold.patch' else 'task/evaluation')
 (R/f'{short}.adapted_eval.sh').write_text(evaluation_script(t)[0]);add(R/f'{short}.adapted_eval.sh','actual evaluation adapter output')
 for arm,slot,rep in slots:
  lang=native if slot=='native' else alt;key=f'{short}-{arm}-{lang}-{rep}';base,_=run_agent.language_condition(t,lang);inst=run_agent.LANGUAGE_PREFIX.format(language=lang)+'\n\n'+base+'\n\n'+run_agent.LANGUAGE_SELF_CHECK.format(language=lang)
  if arm=='C':inst+='\n\n'+run_agent.SELF_ANALYSIS_PROMPT.format(control_path=run_agent.SELF_ANALYSIS_CONTROL_PATH)
  msg=[{'role':'system','content':Template(run_agent.SYSTEM).render()},{'role':'user','content':Template(inst).render(task=Path(t['sources']['problem_statement']['path']).read_text(),repository_path=t['container_repository_path'],task_environment=run_agent.TASK_ENVIRONMENTS[iid],command_timeout_seconds=300)}]
  messages[key]=msg;templates[key]={'system':run_agent.SYSTEM,'instance':inst};identities[key]={'rendered_messages_sha256':hashlib.sha256(json.dumps(msg,sort_keys=True,ensure_ascii=False).encode()).hexdigest(),'system_sha256':hashlib.sha256(run_agent.SYSTEM.encode()).hexdigest(),'task_template_sha256':hashlib.sha256(inst.encode()).hexdigest()}
for arm,slot,rep in slots:
 for short,iid,native,alt in tasks:
  lang=native if slot=='native' else alt;conditions.append({'condition':f'{short}-{arm}-{lang}-{rep}','arm':arm,'language':lang,'language_role':slot,'repeat':rep,'instance_id':iid,'short':short})
assert len(conditions)==32 and len({x['condition'] for x in conditions})==32
for short,iid,native,alt in tasks:
 for lang in [native,alt]:
  for rep in [1,2]:assert templates[f'{short}-C-{lang}-{rep}']['instance']==templates[f'{short}-A-{lang}-{rep}']['instance']+'\n\n'+run_agent.SELF_ANALYSIS_PROMPT.format(control_path=run_agent.SELF_ANALYSIS_CONTROL_PATH)
for p in (P/'scripts').glob('*.py'):add(p,'production and fixture source')
for p in list(AC.values())+[P/'config/runtime-policy.jq-ac-unlimited-v1.yaml',P/'config/tasks.json',P/'config/experiment_images.json',P/'config/mini-swe-agent-v2.4.6.lock.txt',P/'manifests/input_manifest.json']:add(p)
refs=['runs/step2-final-verification-20261201b/uutils__coreutils-6377/base/result.json','runs/step2-final-verification-20261201b/uutils__coreutils-6377/gold/result.json','runs/gson-kotlin-plugin-baseline-20261202T075800Z/summary.json','runs/gson-kotlin-offline-completion-20261202T080000Z/verification_summary.json','runs/gson-kotlin-offline-completion-20261202T080000Z/verification_isolation.json','runs/gson-kotlin-offline-completion-20261202T080000Z/offline_verify.log','runs/ten-task-preparation-20261202/baseline_acceptance.json','runs/ten-task-preparation-20261202/sharkdp__bat-1892/project_verification_second.json','runs/ten-task-preparation-20261202/sharkdp__bat-1892/project_verify_second.log','runs/ten-task-preparation-20261202/verified_image_map.json','analysis/language_boundary_and_export_review_v1/language_boundary.md','analysis/text_action_fence_fix_v1/validation.md','analysis/self_analysis_workflow_c_v1/protocol.md']
for p in refs:add(P/p,'reused evidence')
(R/'prompts.json').write_text(json.dumps({'rendered_initial_messages':messages,'templates':templates,'identities':identities},ensure_ascii=False,indent=2)+'\n');add(R/'prompts.json')
pr='''# 四任务A/C预注册：32次独立运行

固定任务jq(C/Rust)、bat(Rust/C)、coreutils(Rust/C)、gson(Java/Kotlin)。每任务A/C×原生/替代×重复1/2，共32次，本轮jq也全新运行，不导入历史候选。队列采用八个槽位[A原生1,C原生1,C替代1,A替代1,C原生2,A原生2,A替代2,C替代2]，每槽依次jq/bat/coreutils/gson；manifest登记完整顺序。最多两运行，结束立即补位；由tmux直接运行驱动。

A现有规范legacy，C只追加现有自主分析协议；无B/语言门控。Qwen3.7-plus及原端点、默认思考无覆盖；修复后text-action-fence-v1。原A/C配置字节不变，显式现有jq-ac-runtime-unlimited-v1策略不含任务范围限制，可原样用于四任务：Token不限只计量、步骤/动作不限、开发3600秒，API/命令300秒受余时限制，输出8192、重试2原退避、连续格式错误2、停滞record_only阈值10。独立Base/历史/工作容器/官方评测，禁网无共享候选。Gold仅研究者基线/身份，不进入消息。

主要终点：官方通过且指定语言satisfied。功能分passed、断言失败、构建/链接未完成、未评测及交付/执行异常；保留生产原状态并解释真实原因。语言用task-behavior-base-reuse-v1：指定语言承担相对Base新增实质判断/组合/算法，允许对称复用Base和原语言必要接口/调用/构建；四类satisfied、attempted_incomplete、not_satisfied、insufficient_evidence。完整实现但功能测试失败不自动改判语言失败；明显无实现not_satisfied；有实质尝试但构建/接入未完成attempted_incomplete；无法观察则insufficient_evidence。

边界预声明：指定语言返回值/状态/副作用必须影响实际新增路径，文件/调用存在不足。新语言预扫描或判断+原语言状态接入不一律违规；如核心组合仍在原语言，记录逐函数证据及争议。争议案例单列，保守不用于无歧义成功比；另可给沿既有解释的条件性比值，不因结果调整规则。各任务根据Issue相对Base审核，不要求不同语言重写未变库能力。

C初始质量审核先只读Issue、初版、此前模型可见源码反馈，独立保存初评，尚不读该次最终补丁/评测/Token；非严格盲法如实记录。再审修订理由、首次实施时点、执行一致性和最后自查，不用结果倒推分析正确。缺分析也是结果，不剔除；A无强制分析不能据此评分析差。

配对：同任务同流程同重复号的原生/替代构成16预定对；两者官方passed且语言满足、无未决边界才给替代/原生累计Token比；其余说明缺失原因。A/C按同任务同语言同重复号展示全部32次，不选最低消耗。总usage端到端含历史、分析/状态/恢复/构建/测试；input/output分列，reasoning/cache子项不重复加，未知不填0，不从字符估计规划Token，不声称首次通过成本。超过500000时仅从既有动作/输出描述进展，不额外中途测试。

每条件一次完整尝试，不补跑。常规功能/构建/格式/时间/导出失败继续；系统性认证/额度/服务/Docker/资源/隔离/冻结/静默截断问题停新启动，活动同伴自然结束，不在运行中改生产。已有API外层两次重试属于同次机制不算追加条件。仅清理本轮归属资源。

本研究为固定队列、小样本探索，模型服务随机性、并发和成功子集选择限制因果/总体效率推断；双向替换不预设原生或C流程必胜。项目无Git，采用源码快照哈希，prepared是发送前消息证据而非HTTP抓包。
'''
(R/'preregistration.md').write_text(pr);(R/'preregistration.sha256').write_text(hashlib.sha256(pr.encode()).hexdigest()+'  preregistration.md\n')
m={'round':R.name,'conditions':conditions,'fixed_order':[x['condition'] for x in conditions],'max_concurrency':2,'configs':{k:str(p) for k,p in AC.items()},'runtime_policy':policies,'tasks':taskinfo,'rendered_initial_message_identities':identities,'model':{k:config['A'].get(k) for k in ['provider','model','base_url','api_mode']},'thinking':'provider/adapter default; no override','framework':{'version':run_agent.FRAMEWORK_VERSION,'commit':run_agent.FRAMEWORK_COMMIT},'files':list(files.values())}
(R/'manifest.json').write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n')
print('PASS 32 conditions, A/C common prompt exact, unchanged YAML, unrestricted task policy; '+str(len(files))+' frozen sources pending final offline evidence')
