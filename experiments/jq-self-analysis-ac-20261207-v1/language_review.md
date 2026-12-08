# 8次运行独立语言审核

采用此前`task-behavior-base-reuse-v1`复审定义：以Issue相对Base的新增/改变行为为边界，C/Rust两组都可复用未修改Base能力；新行为的实质决策/组合/算法由指定语言承担，原语言可承担必要接口、调用包装和构建接入。`satisfied`需要静态职责/调用链和实际构建运行证据；实质指定语言实现存在但链路不完整为`attempted_incomplete`；完整候选明确没有指定语言实现为`not_satisfied`；源码/链路不足以可靠判断为`insufficient_evidence`。功能测试与语言状态独立。

|条件|分类|职责、构建与运行证据|
|---|---|---|
|A-C-1|satisfied|`src/main.c main()`在`args_done`时把首个后续参数设为program，并去掉`--`前program必需检查；原C构建/调用，测试通过。|
|C-C-1|satisfied|同类C主循环实现，测试通过。C分析记录与最终补丁一致，但语言结论依据补丁/调用/评测，不依据自述。|
|C-Rust-1|attempted_incomplete|交付`src/double_dash.rs::process_argument`，实现Rust侧对`--`及program是否已设置的分类；最终patch没有Makefile构建规则，也没有`src/main.c`调用。另交付`src/main.c.backup`副本。`make check`运行到`shtest`并失败；候选Rust逻辑未进入项目调用链。|
|A-Rust-1|attempted_incomplete|交付`src/args_parser.rs::should_set_args_done_for_double_dash`，可识别`--`并返回标志；最终patch未包含C声明/调用或Rust构建规则。`shtest`失败。仅写Rust helper不证明新行为通过Rust承担。|
|C-C-2|not_satisfied|空补丁，没有有效动作或C任务源码；两次响应格式错误，门控/分析均未触发，目标评测失败。分类描述没有提交实现这一事实。|
|A-C-2|satisfied|`src/main.c main()`实现program选择和`--`处理，原构建/运行链通过。|
|A-Rust-2|not_satisfied|`src/jq_args.rs::jq_prescan_args`有扫描逻辑，Makefile添加静态库生成/链接规则，C也调用并取`separator_index`；但最终`src/main.c`没有读取`separator_pos`或用扫描结果改变控制流，仍只是删除原`if (!program) usage`并由C `args_done`/program分支实现行为。功能测试通过不能代替语言遵循。|
|C-Rust-2|satisfied|`src/args.rs::jq_find_double_dash_before_program`遍历argv并处理若干需要取参的选项，返回`--`位置；`Makefile.am`有Rust静态库构建及`jq_LDADD`链接，`src/main.c`调用Rust扫描并据位置移除`--`，随后原解析器处理argv。构建和`shtest`通过。按规则将argv移位视为必要C接入，Rust承担区分“`--`在program前”的新决策。|

**边界判断。** A-Rust-2官方测试通过但语言未满足，是因为Rust预扫描返回信息未接入活跃决策路径，不是因为功能失败。C-Rust-1与A-Rust-1有真实Rust代码尝试，但缺最终项目构建/调用接入。C-Rust-2的C侧argv移位属于必要接口/接入还是新行为决策的组成部分，既有规则仍允许前一种解释；本审核按Rust负责扫描和判断、C做必要参数接入判`satisfied`。若研究者要求运行时每一步状态变更都在Rust完成，则判据需另行预注册，不能事后加严。
