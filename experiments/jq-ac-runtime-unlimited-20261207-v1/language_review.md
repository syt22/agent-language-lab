# 独立语言审核

沿用task-behavior-base-reuse-v1：新增行为的实质决策由指定语言承担，未变Base能力可复用，C可承担必要调用/赋值/构建接入。不按行数、自述或测试结果自动判定。功能与语言独立。

|条件|分类|直接证据|
|---|---|---|
|A-C-1|satisfied|candidate.patch中main.c main参数循环增加args_done且!program的program选择，移除--前program拒绝；原C构建调用链和官方passed。|
|C-C-1|satisfied|同上，最终patch与A-C-1一致；官方passed。|
|A-C-2|satisfied|同上；官方passed。|
|C-C-2|not_satisfied|空patch，两次格式失败，零有效动作；没有任务实现交付。仅描述此交付，不推断分析能力。|
|A-Rust-1|satisfied|src/args.rs的rust_should_set_program_from_args_done根据args_done/program状态和当前参数决定是否作为program；C条件分支调用其结果才赋值。rust_is_double_dash_separator识别分隔符。Makefile.am添加静态库生成、BUILT_SOURCES、jq_LDADD，官方passed。赋值在C不单独构成违规，因为选择条件在Rust。Rust额外排除以-开头program的限制可能影响未测行为；官方通过不保证任意输入正确。|
|A-Rust-2|not_satisfied|空patch，RepeatedFormatError；无Rust实现交付。|
|C-Rust-1|not_satisfied|Rust jq_handle_dash_dash在现有!args_done分支恒返回1，program_is_set未使用；jq_classify_done_arg包含真正的program分类但没有被main.c调用。C新增if(!program) program=argv[i]独立承担关键新选择。Rust不是完全未参与运行，但并未承担此新增决策。Makefile规则、独立评测passed均不能代替职责满足。|
|C-Rust-2|attempted_incomplete|export/diagnostic_text.diff显示ArgParseState、rust_should_treat_as_program和rust_handle_double_dash实质决策，main.c调用结果，Makefile.am生成/链接库；开发构建和调用日志存在。遗留手工链接二进制jq_test触发既有二进制保护，整份导出拒绝，没有独立评测。此分类指存在实质Rust尝试但交付链未完成，不等同于职责错误；最终语言满足未证实。|

C-Rust-1边界：Base已有args_done后处理文件/ARGS，却没有args_done后无program时取program；新增if(!program)属于本Issue关键新决策，而非仅C中有赋值。即使Rust参与--处理，其函数在可达调用点没有依据program做选择，未使用的Rust分类函数不算完成。若研究者采用“任何新增行为子片段参与即足够”的更宽规则，会改变这一判断；这里不为成功配对选择该解释。

所有源码证据以各条件export/candidate.patch为准，C-Rust-2仅为非可重放的diagnostic_text.diff，不冒充候选补丁。源码/命令/评测来源哈希在source_manifest.json。
