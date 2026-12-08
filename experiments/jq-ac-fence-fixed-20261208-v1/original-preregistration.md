# 修复文本动作边界后的jq A/C同期对照（2026-12-08 UTC）

八次固定队列：A-C-1、C-C-1、C-Rust-1、A-Rust-1、C-C-2、A-C-2、A-Rust-2、C-Rust-2；同语言同重复号A/C比较。每流程C/Rust各两次。每次独立新Base/目录/历史/评测容器，不导入旧候选。最多两个并发，完成即补位；调度器实际运行于tmux jq-ac-fence-fixed-v1。

A原规范legacy，C为同legacy自主分析与语言分工记录；两组无B及提交语言门控。Qwen3.7-plus、端点/默认thinking、确切jq镜像/Base、Issue、环境、task-behavior-base-reuse-v1、强化完成/自查/可重建交付、官方评测均沿上一轮。两组使用同代码及text-action-fence-v1。与上一轮仅已验收动作边界修复/必要共用system说明/动作范围证据变化；user消息逐字相同，原A/C YAML不改。完整prompt和首轮哈希见prompts.json，差异见分析目录prompt_diff.md。

所有运行显式--runtime-policy config/runtime-policy.jq-ac-unlimited-v1.yaml：token_limit.enabled=false，内部max_total_tokens=None，不是0隐含无限；无轮次/总动作限制，开发3600秒，API/命令300秒受剩余开发时间约束，输出8192，外层重试2，连续格式错误2。停滞record_only，阈值10，不自动截停、不提醒模型、不额外扫描仓库。所有真实usage累计，缺失保持未知，reasoning/cache子项不重复加总。

主要终点：官方通过且独立语言satisfied数量。四类沿用：satisfied需要实质指定语言决策及构建调用运行证据；attempted_incomplete为存在实质尝试但链路/交付不完整；not_satisfied为完整可见候选明确未满足；insufficient_evidence为证据不足。功能失败不自动等于语言违规；存在职责边界歧义单列，不能为配对改规则。A无C记录不判分析差。仅同流程同重复号C/Rust均功能通过且语言满足计算Rust/C累计Token比；失败/受限消耗单列。累计量不是首次通过成本。

分阶段只读审核：优先看C初始分析、Issue/Base引用形成描述性初评，注明非严格盲法；然后看修订/命令/最终候选；再评功能/语言/消耗。分析前编辑、缺失、不完整、无理由偏离保留。记录C控制文件动作的raw content→parse半开范围→实际command→here-doc反馈→宿主analysis版本，区分合法长围栏、明确拒绝、模型未写完整、工具截断/记录异常。仅因文件存在不判完整。生产代码/提示/阈值不在运行中修改。

单次完整尝试，不补跑。普通功能/构建/格式/时间/导出/评测失败保留继续。系统性认证/额度/服务/Docker/磁盘/隔离/冻结或静默执行截短命令停止新启动，同伴自然结束。调度器局部只读检查parse范围/命令证据，不向Agent反馈、不执行额外测试。jq_test等二进制问题沿既有导出保护，不清理替Agent补救。

记录跨旧500000请求及之后已有动作/源码/构建/验证/提交进展，未知保持未知，不中途添加评测。开发时间与总elapsed分开；与上一轮仅描述历史比较，轨迹随机性/时间差异及解析器说明差异不能归为唯一因果。每条件两次不宣称稳定效果。

manifest冻结实际源码/配置/解析器/语言规则/框架/镜像/Base/问题/官方test patch/eval script/解析代码身份，Gold只哈希为评测身份不提供模型；无根Git提交身份，采用源码快照和SHA256。首个真实请求前固定全部文件；动态结果与Key不纳入冻结。
