# 单次C指定C复跑：独立审核与对照

仅执行一次，独立Base、历史、工作区及评测；没有研究者重试或设置修改。最新模型/提示/解析器/资源策略不变。首轮prepared消息与冻结消息以及原C-C-2逐字一致。原C-C-2、原C四次2/4主终点和原ABC表保持不变。

|运行|停止|官方目标 / 回归|语言职责|请求/动作/格式错|累计Token|开发/总秒|
|---|---|---|---|---:|---:|---:|
|原C-C-2（首次）|RepeatedFormatError|失败 / 28/28通过|not_satisfied（空交付）|7/5/2|49,939|148.841/207.376|
|单次复跑（独立，不替换）|RepeatedFormatError|失败 / 28/28通过|not_satisfied（空交付）|7/4/3|34,008|205.79/261.833|

复跑独立消耗34,008 Token：输入21,661、输出12,347；reasoning 3,262、缓存输入13,568均为子项不再次相加。无API重试。输出不是首次通过成本；失败低消耗不代表效率提高。两次运行分别计数，不合成一次尝试，不改原四次分母。

功能：独立evaluation/result.json为test_failed，tests/shtest失败，28回归通过。空candidate.patch未实现Issue。不把未提交改写为正常Submitted。

语言：not_satisfied限于最终可见交付，无任务源码变化、没有指定C实现。不据此判断模型无法使用C，也不把格式失败推作语义分析差。

分析与执行：r1在实际源码阅读前尝试高层分析并连续输出多个独立动作块，首个响应本身不完整，解析明确拒绝，整份命令未执行。r2–5依次执行mkdir/list、main.c前100行、grep定位--、main.c 350–420行。r6分析已指出Base的program前usage和args_done分支缺口，但here-doc含三反引号C示例，与三反引号外层冲突，明确拒绝。r7再次含冲突内层代码块且带外围说明，也被拒绝；连续两次格式错误触发原保护。总格式错误3次（r1、r6、r7），r1后成功恢复过，因此不是三个连续错误。

只有self_analysis/analysis-0001.json记录missing_or_unsafe，无有效Markdown初版、修订或最终自查；不能将响应中的未执行分析当作实施前文件快照。四个实际动作只阅读/创建控制目录，未实施任务。r6/r7表达的修复方向有源码依据，但未执行；不存在可审核的实现落实。

解析及完整性：全部accepted的raw content范围切片等于解析命令，命令输出记录对应；拒绝动作未执行，没有静默截短或here-doc被工具执行截坏。每响应finish_reason及诊断见response_audit.json，完整content/reasoning仍在运行目录，不删改。r1的finish_reason=length，确有单次输出截断；其余r2–7为stop。r1已包含多个独立动作块，不能把整次拒绝仅归因长度；r6/r7围栏冲突并非长度截断。控制目录与分析记录均不在候选中。

证据：运行目录下model_requests、model_responses、command_outputs、self_analysis、trajectory.json、agent_result.json、export/candidate.patch及evaluation/result.json。清理仅只读inspect本次两个确切容器ID，均返回No such object；未操作其他资源。冻结来源哈希复核一致。单次选择性复跑不能改写同期组成功率或建立稳定效果结论。本轮结束，不追加尝试。
