# 结论：jq提交语言门控同期对照

8次预定运行均完成，按固定队列执行，最大并发为2，调度器直接运行于tmux会话`jq-submit-gate-ab-v1`。没有调度器级停止；8个开发容器和8个独立评测容器均在结果中记录为已清理。调度器状态、tmux启动证据和清理状态分别见运行目录中的`progress.json`、`tmux_launch_evidence.json`及各`agent_result.json`/`evaluation/result.json`。

主要终点是官方评测通过且独立语言审核满足：4/8。A为2/4、B为2/4；C为4/4，Rust为0/4。官方评测单独通过5/8（A 3/4、B 2/4），另有2次`tests/shtest`失败和1次测试未完成。C两个A/B配对均通过功能与语言审核；Rust没有一项被审核为满足指定语言。

门控只在B-C-1和B-C-2到达提交点，两次均为`allow`，没有`reject`、`unknown`、检查器错误或退回反馈。两项候选随后都通过测试，但独立语言审核依据C源码本身，而不是allow判定。其余6次均未到门控：3次Token预算停止（包括两次报告usage略过500,000上限的最后响应计量），1次重复格式错误停止；Rust-1两组中一项测试通过、一项`shtest`失败，Rust-2 A在链接处失败且测试不完整、B没有候选源码补丁。不能将这些运行描述为收到门控反馈后仍未修复。本轮没有观察到门控触发并促成语言实现改变的情况，因此没有证据表明门控改善了主要终点。

总API usage为2,729,667 Token，包含全部请求及门控后续上下文开销；没有字符数估算或规划Token扣减。各次输入、输出、reasoning、缓存和耗时见`results.csv`。它们是全过程停止时usage，不代表首次成功成本。按预注册口径，没有同一流程内同时功能通过且语言满足的C/Rust配对，因此不计算成功实现Token比。

运行前manifest和预注册文件未逐项列出评测材料目录中的`test.patch`、`eval_script.sh`、`task_record.json`以及每个实际渲染首轮消息哈希。运行后`run_config.json`、首轮prepared-message快照及sidecar提供了事后身份核对；这项冻结清单覆盖缺口保留在`preregistration_identity_audit.md`中，没有改写原manifest。prepared messages是适配器发送边界的脱敏快照，不是HTTP抓包。所有预定条件、语言结论、门控事件和评测记录见`results.csv`、`paired_results.json`及`language_and_gate_review.md`。

每条件仅两次，队列固定且最多两个任务并发，存在模型采样和时间顺序影响。结果只描述这8次实验，不能支持稳定成功率、唯一因果归因或对其他任务的外推。B的干预是“预先说明门控＋提交时必要源码检查及可能反馈”的组合；由于本轮没有reject/反馈，不能单独估计反馈机制的效果。
