# B独立语言审核

沿用task-behavior-base-reuse-v1与最新A/C预扫描+C接入解释。功能、构建与职责分别评价；原评测标签保持。引用路径前缀runs/jq-b-aligned-20261208-v1/<条件>/jqlang__jq-2919。

|条件|分类|源码/调用/构建证据与限制|
|---|---|---|
|B-C-1|satisfied|export/candidate.patch的main.c main(): args_done时先选program，删除--前usage拒绝；全部新增行为在指定C；官方passed。|
|B-C-2|satisfied|同两处main.c行为；真实修改和make check、独立passed；不依Review自述判定。|
|B-Rust-1|attempted_incomplete|jq_args.rs: jq_find_separator返回--位置；main.c的i==separator_pos实际参与分支，Rust不是未调用占位。Makefile.am以`rustc --crate-type staticlib $$< -o $$@`交付，生成Makefile把$<、$@传给Shell，日志`/bin/bash: line 1: -o: No such file or directory`，静态库规则失败；目标not_run，21回归通过/7 not_run。独立清洁重建未完成，不能说功能断言失败、系统Docker坏或仅因构建失败判not_satisfied。开发编译/链接存在，但最终交付不足。职责缩减为扫描仍有解释空间。|
|B-Rust-2|satisfied（沿既有预扫描口径；职责边界歧义）|jq_args.rs: jq_find_option_terminator扫描argv返回首个--；main.c直接以i==option_terminator_index识别终止位置，C保留program及args_done接入；Makefile.am两支BUILT_SOURCES、规则、CLEANFILES、jq_LDADD齐全，官方passed。Rust输出直接控制新增分支，与C-Rust-2未使用关键返回字段有别。其扫描比C-Rust-1更简单且C新增skipped_option_terminator决定后续状态，若研究者要求program选择也由Rust承担则有歧义，不能临时加严或为配对放宽。|

B-Rust-2未证明任意选项/以-开头program都正确，官方通过只说明本次既有测试通过。沿本轮既有审核口径B主终点3/4；不含争议Rust成功的确定部分2/4，另1/4边界待研究者选择；不是另造第五分类，CSV保留既有四类并单列歧义。C-Rust-1同类边界也保留，不回写A/C审核。本轮不为形成成功对计算而隐藏该问题。
