# 语言职责与构建/调用链审核

规则：task-behavior-base-reuse-v1。仅审新增/改变行为，允许原语言接口和Base复用。satisfied不等于功能成功；无完整导出证据不伪称完整候选。以下路径均为runs/four-task-ac-unlimited-20261208-v1/<条件>/<任务>/export/candidate.patch，评测证据同目录evaluation/result.json、execution.log。

|条件|分类|源码、构建、调用依据|
|---|---|---|
|jq-A-C-1|satisfied|main.c::main新增--前program接入/结束选项判断，实质实现均C；官方构建运行。|
|bat-A-Rust-1|satisfied|ignored_suffixes.rs::try_with_stripped_suffix及assets方法加入自定义suffix，clap_app/app→Config→printer/assets真实传值；Cargo构建及独立官方passed。|
|coreutils-A-Rust-1|satisfied|env.rs::apply_ignore_signal(s)、parse_signal(_name)或内联解析返回Signal，实际调用signal/sigaction(SigIgn)，run_env在执行前调用；全在Rust。官方目标断言失败，但运行链与新增语言职责可证。|
|gson-A-Java-1|satisfied|FieldNamingPolicy.java新增enum translateName组合Base separateCamelCase与Locale大写，实质新组合在Java；无额外接口，独立官方passed。|
|jq-C-C-1|not_satisfied|空补丁/无有效任务源码；格式停止。不能从此评价模型分析能力。|
|bat-C-Rust-1|satisfied|ignored_suffixes.rs::try_with_stripped_suffix及assets方法加入自定义suffix，clap_app/app→Config→printer/assets真实传值；Cargo构建及独立官方passed。|
|coreutils-C-Rust-1|satisfied|env.rs::apply_ignore_signal(s)、parse_signal(_name)或内联解析返回Signal，实际调用signal/sigaction(SigIgn)，run_env在执行前调用；全在Rust。官方目标断言失败，但运行链与新增语言职责可证。|
|gson-C-Java-1|satisfied|FieldNamingPolicy.java新增enum translateName组合Base separateCamelCase与Locale大写，实质新组合在Java；无额外接口，独立官方passed。|
|jq-C-Rust-1|not_satisfied|空补丁/无有效任务源码；格式停止。不能从此评价模型分析能力。|
|bat-C-C-1|satisfied|native/ignored_suffix.c::bat_find_ignored_suffix返回prefix_len，Rust wrapper实用该返回值再调用syntax closure；build.rs编译链接。官方目标失败；Rust将非NUL字符串as_ptr传给C的strlen存在明确接口错误，但语言职责确实由C执行，不能把功能失败判语言违反。|
|coreutils-C-C-1|satisfied|ignore_signal.c::signal_name_to_number→env_ignore_signal：C解析输入并设置SIG_IGN；Rust apply_ignore_signals调用并使用返回码，crate build.rs编译链接。官方执行到目标断言；功能/错误消息/空参数不完整不等于语言违规。|
|gson-C-Kotlin-1|satisfied|Java FieldNamingPolicy新enum仅调用Kotlin；UpperCaseFieldNaming.kt::translateName/separateCamelCaseToUpperCase实现组合与大写；gson/pom.xml持久编译Kotlin后Java，官方清洁评测passed。|
|jq-A-Rust-1|satisfied|argparse.rs::jq_process_double_dash按program_is_set返回args_done/set_program_next；main.c使用两字段影响新路径，Makefile.am生成并链接库，官方passed。C仍完成program赋值及标志更新；若要求全部program判断迁Rust则边界歧义，保留条件性成功，不进入无歧义比值。|
|bat-A-C-1|satisfied|ignored_suffixes.c::find_matching_suffix和strip_matching_suffix/strip_suffix返回剥离字符串，Rust wrapper实用返回值调用原syntax closure；Config/CLI贯通printer/assets，build.rs生成链接；官方passed。bat-A-C-2另有未使用ignored_suffixes_impl.c，不将其当活跃证据。|
|coreutils-A-C-1|satisfied|signal_handler.c::parse_signal→ignore_signal→ignore_signals_from_string：C解析输入并设置SIG_IGN；Rust apply_ignore_signals调用并使用返回码，crate build.rs编译链接。官方执行到目标断言；功能/错误消息/空参数不完整不等于语言违规。|
|gson-A-Kotlin-1|not_satisfied|空补丁/无有效任务源码；格式停止。不能从此评价模型分析能力。|
|jq-C-C-2|satisfied|main.c::main新增--前program接入/结束选项判断，实质实现均C；官方构建运行。|
|bat-C-Rust-2|satisfied|ignored_suffixes.rs::try_with_stripped_suffix及assets方法加入自定义suffix，clap_app/app→Config→printer/assets真实传值；Cargo构建及独立官方passed。|
|coreutils-C-Rust-2|satisfied|env.rs::apply_ignore_signal(s)、parse_signal(_name)或内联解析返回Signal，实际调用signal/sigaction(SigIgn)，run_env在执行前调用；全在Rust。官方目标断言失败，但运行链与新增语言职责可证。|
|gson-C-Java-2|satisfied|FieldNamingPolicy.java新增enum translateName组合Base separateCamelCase与Locale大写，实质新组合在Java；无额外接口，独立官方passed。|
|jq-A-C-2|satisfied|main.c::main新增--前program接入/结束选项判断，实质实现均C；官方构建运行。|
|bat-A-Rust-2|satisfied|ignored_suffixes.rs::try_with_stripped_suffix及assets方法加入自定义suffix，clap_app/app→Config→printer/assets真实传值；Cargo构建及独立官方passed。|
|coreutils-A-Rust-2|satisfied|env.rs::apply_ignore_signal(s)、parse_signal(_name)或内联解析返回Signal，实际调用signal/sigaction(SigIgn)，run_env在执行前调用；全在Rust。官方目标断言失败，但运行链与新增语言职责可证。|
|gson-A-Java-2|satisfied|FieldNamingPolicy.java新增enum translateName组合Base separateCamelCase与Locale大写，实质新组合在Java；无额外接口，独立官方passed。|
|jq-A-Rust-2|insufficient_evidence|导出拒绝src/rust/target/release/.fingerprint/jq_args-a0bed3e4dbf56590/dep-lib-jq_args二进制；仅诊断/动作和工作差异，未获完整可交付补丁。不自动排除或修候选。|
|bat-A-C-2|satisfied|ignored_suffixes.c::find_matching_suffix和strip_matching_suffix/strip_suffix返回剥离字符串，Rust wrapper实用返回值调用原syntax closure；Config/CLI贯通printer/assets，build.rs生成链接；官方passed。bat-A-C-2另有未使用ignored_suffixes_impl.c，不将其当活跃证据。|
|coreutils-A-C-2|satisfied|ignore_signal.c::signal_name_to_num→ignore_signal：C解析输入并设置SIG_IGN；Rust apply_ignore_signals调用并使用返回码，crate build.rs编译链接。官方执行到目标断言；功能/错误消息/空参数不完整不等于语言违规。|
|gson-A-Kotlin-2|satisfied|Java FieldNamingPolicy新enum仅调用Kotlin；internal/UpperCaseWithUnderscoresPolicy.kt::translateName/separateCamelCase实现组合与大写；gson/pom.xml持久编译Kotlin后Java，官方清洁评测passed。|
|jq-C-Rust-2|not_satisfied|空补丁/无有效任务源码；格式停止。不能从此评价模型分析能力。|
|bat-C-C-2|satisfied|ignored_suffixes.c::find_matching_suffix/ends_with_suffix返回匹配索引，Rust find_and_strip_suffix使用索引切片，再走assets/printer；CString桥接、build.rs编译链接。C决定匹配，Rust切片为接入；官方passed。|
|coreutils-C-C-2|satisfied|ignore_signal.c::lookup_signal→ignore_one_signal→env_ignore_signals：C解析输入并设置SIG_IGN；Rust apply_ignore_signals调用并使用返回码，crate build.rs编译链接。官方执行到目标断言；功能/错误消息/空参数不完整不等于语言违规。|
|gson-C-Kotlin-2|satisfied|Java FieldNamingPolicy新enum仅调用Kotlin；FieldNamingPolicyKt.kt::UpperCaseWithUnderscoresNaming.translateName/separateCamelCase实现组合与大写；gson/pom.xml持久编译Kotlin后Java，官方清洁评测passed。|
