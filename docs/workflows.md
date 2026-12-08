# 保持的流程和技术设置

run_agent.py是规范入口。A默认legacy；B独立explicit-design-state-v1，JSON Design→Implement→Review及唯一状态注入，允许Design内细化；C为legacy+self-analysis-c-v1 Markdown初版、修订、最终对照，不加提交门槛。提交语言门控保留独立可选、默认关闭，不叠加B/C。

文本外层反引号N≥3、闭合长度必须匹配且长于正文围栏；歧义拒绝而不执行前半段。保存prepared messages、完整脱敏响应/usage、解析字符范围、原始命令输出与模型可见前缀。prepared不是HTTP抓包。

原A/C配置500000上限不改语义；显式runtime-policy.jq-ac-unlimited-v1关闭累计Token上限，步骤/动作不限、开发3600秒、API/命令300秒受余时限制、输出8192、重试2、连续格式错误2，停滞仅记录。历史名称含jq，代码无任务白名单。

语言规则task-behavior-base-reuse-v1：指定语言承担Issue相对Base新增实质判断/组合/算法；允许原语言接口、构建及未变Base复用。不凭扩展名、调用存在、自述或测试通过自动判语言满足。

生产导出保护、Docusaurus精确生成例外与独立禁网官方评测保持。不得迁移开发产物替模型补构建；历史失败不在迁移中修复。初始分析、修订依据、执行一致性、功能、语言分别审核。
