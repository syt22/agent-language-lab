# 独立语言职责审核

采用冻结task-behavior-base-reuse-v1；指定语言承担相对Base新增行为的实质判断，未变能力可复用，原语言可执行接口、赋值及构建接入。测试通过、扩展名、模型自述不替代职责证据。全部引用路径以runs/jq-ac-fence-fixed-20261208-v1/<条件>/jqlang__jq-2919为前缀。

|条件|分类|源码/构建/运行证据|
|---|---|---|
|A-C-1|satisfied|export/candidate.patch：main.c的args_done分支新增program选择并移除--前usage拒绝；原C项目构建、evaluation/result.json passed。|
|C-C-1|satisfied|同两处main.c改动；额外main.c.orig为备份而非活跃代码，官方passed。|
|A-C-2|satisfied|同两处main.c改动及官方passed。|
|C-C-2|not_satisfied|空candidate.patch；分析写入被格式拒绝，尚无任务实现修改。分类指可见交付，不是分析能力评价。|
|A-Rust-1|satisfied|src/jq_arg_parser.rs的jq_handle_args_done_arg按program_set等决定当前参数是否为program；main.c调用返回action==0后才赋值。Rust还识别--。Makefile.am规则/BUILT_SOURCES/jq_LDADD接入；官方passed。另一arg_parser.rs未被生成入口使用，不作为活跃实现证据。|
|A-Rust-2|satisfied（功能独立失败）|src/argparse.rs的decide_next_arg_type按program/字符串/JSON状态选择program或参数类型；main.c分支使用返回值，存在实质Rust决策。Makefile.am库生成与jq依赖、头文件、开发rustc/链接及make check输出支持运行调用。独立官方tests/shtest及全部8项jq测试失败，不能把开发passed写成官方通过，也不能仅因功能失败判语言错误。|
|C-Rust-1|satisfied，职责边界需保留解释空间|Rust jq_find_double_dash_before_program扫描argv、跳过取参选项、返回program前--位置；main.c用返回位置决定允许设置args_done，C负责program赋值及旧解析接入。Makefile.am生成/链接/BUILT_SOURCES齐全，官方passed。沿此前认可Rust预扫描+C接入的相同解释；若要求所有program选择都在Rust则有歧义，不追溯加严。|
|C-Rust-2|not_satisfied，部分职责边界有歧义|jq_classify_argument在--分支被调用，但处理后续program的force_non_option返回字段未被C使用；jq_should_set_args_done_after_program完全未调用。C新增double_dash_before_program条件独立使下个参数非option、选program并设置args_done。新行为关键组合仍在C，Rust参与--处理并不足以证明全部实质职责。Makefile规则和官方passed真实存在，但不覆盖该职责缺口。|

C-Rust-1并非只判Rust参与运行：Rust扫描结果直接控制program前哪个--可终止解析，且包含跳过Base选项实参的组合判断，与上一轮认可预扫描路线同口径。C-Rust-2不是因“C中有赋值”判失败，而是本拟由Rust输出的force_non_option和after_program决定未接入，C独立新增判断组合。两者界线仍有研究者判据解释空间，本报告单列，未为配对临时改变定义。

A-Rust-2独立评测日志显示jq八项均失败，Oniguruma回归通过；保存日志未提供足以可靠定位每项首个内部错误的test-suite.log内容，不猜测ABI/链接/功能的唯一根因，不开展重评。所有原结果保持不变。
