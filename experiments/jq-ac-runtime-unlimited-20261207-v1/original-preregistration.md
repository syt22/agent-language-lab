# jq A/C self-analysis同期对照预注册

日期：2026-12-07 UTC。任务`jqlang__jq-2919`。A为规范legacy；C为同一legacy加Agent自主分析和宿主版本记录。两组均Qwen3.7-plus、相同端点和既有默认思考设置，text actions，同一问题/环境/确切镜像/Base/官方测试/独立评测，语言规则`task-behavior-base-reuse-v1`、强化完成条件、自查及通用可重建交付约定相同。不限轮次、累计Token不限（显式runtime policy关闭）、开发3600秒、输出8192、请求/命令超时300秒、外层重试2次和格式保护不变。

固定顺序：A-C-1、C-C-1、C-Rust-1、A-Rust-1、C-C-2、A-C-2、A-Rust-2、C-Rust-2；最多两个并发，完成即补位。每运行独立新目录/Base/模型历史/评测容器。每条件一次，不补跑。普通任务失败保留并继续；系统性凭据/服务/Docker/资源/隔离/冻结身份错误停止新启动，活动同伴自然结束。

主要描述终点：官方评测通过且独立语言审核满足数量；每流程C/Rust各两次。次要：C初始分析质量、是否早于首次实质编辑、修订依据、执行一致性、源码/构建/调用完成、停止类型、请求/动作/格式重试/usage/耗时及证据完整性。初始分析质量先依Issue、Base和初始分析审核，不查看最终补丁、评测或Token；之后结合命令/修订/候选审核执行；功能与语言独立评价。四类语言定义沿用既有task-behavior-base-reuse-v1复审，不以功能通过、自述或扩展名代替证据。A没有C式记录，不将缺少记录直接评为分析质量差。

仅同流程、同重复号C/Rust双方官方通过且语言满足时报告成功Token比；API整体usage为口径，不估算独立分析Token。reasoning/cache为usage子项，不重复相加。失败消耗单列，累计usage不是首次成功成本。每格两次，不作稳定成功率或唯一因果结论；固定顺序、并发及模型采样构成限制。

C唯一干预为自主分析/职责规划、重要修订与最终执行对照提示及记录机制。无B式状态机、提交门槛、额外模型、任务解法或参考接入。A/C完整渲染首轮消息及哈希见`prompts.json`；代码、配置、规则、评测材料、镜像/Base身份见`manifest.json`。Gold仅哈希登记为研究者/评测身份，不提供给Agent。项目根目录无Git元数据，采用文件SHA-256。

## 独立资源策略（首请求前冻结）
本轮全部8次使用 --runtime-policy config/runtime-policy.jq-ac-unlimited-v1.yaml；原A/C YAML逐字不改。max_total_tokens内部为None并明确token_limit_enabled=false；无动作/轮次上限，开发3600秒、API/命令300秒且受剩余时间约束、输出8192和原重试/格式保护不变。消息与旧A/C渲染首轮一致，没有模型可见500000事实需要替换。
停滞 identical-action-observer-v1：连续10次完全相同command/returncode/模型反馈指纹记录疑似；无法可靠观察任意Shell的全部工作区/外部副作用，首版仅记录，不截停、不提醒模型，不新增Docker扫描。状态未知时不得声称高置信停止；时间兜底。复杂交替循环不自动裁定。
按预定语言/重复配对，主要终点功能且语言满足；独立分析初评后查看执行。新增每次跨500000的请求、动作及之后源码/构建/验证/提交进展，未知保留。总elapsed包括setup/export/eval/清理，development_elapsed仅开发循环。真实usage全部计入，reasoning/cache子项不重加，未知不填0。与旧轮次仅描述比较，不是同轨迹反事实。每条件一次，不补跑。
