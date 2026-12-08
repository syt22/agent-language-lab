# B设计、执行与Review审核

不是语义自动评分。状态accepted只说明结构；每轮当前状态只注入一次，原Issue/公共条件保留。状态版本和准确拒绝原因见state_events.csv。以下请求r与执行动作a不同，不能混称。

- B-C-1：a1先写Design，未读源码，初始“不确定getopt/manual”是设想；后续a2–5读main.c，修订Design在r9接受（Design→Design修复有效），r10接受Implement后才编辑。最终两处C修改与细化设计吻合。r29–32反复Review变更design文字（包括将计划改过去式）触发既有逐字规则，r33回Implement、r34有效Review，后提交。Review所述两处修改与补丁一致；源码实现/测试完成不代表所有边界证明。
- B-C-2：a1先写概括Design，a2–7浏览main.c，r11 Design细化接受、r12 Implement；a10第一次任务编辑后有sed失败/回退(a12)和后续修正，最终两处C实现。r33–36 Review时改变design被拒，r37 Implement、r38 Review后提交。最终Review与补丁基本一致，不把早期高层设想倒称充分源码分析。
- B-Rust-1：a1–5读main.c（全文件输出有12000字符上限后用grep/sed补读），r8初版、r9 Design细化；a9已经写Rust、a10编译，早于r13接受Implement，是实际流程偏离，不是运行器已强制阻止。最初拟Rust给program_index/args_done，后缩为jq_find_separator；修订文字及原因最终记录，但实际实现先于阶段/设计更新。C明确选择下一program并控制状态，职责边界保留。r54/55 Review拒绝、r56 Implement、r57 Review。开发手编库后make check通过的自述不能证明清洁规则；最终$$构建规则失败，Review“All tests pass / ready”未揭示可重建交付缺口。不要归为状态机语义正确性保证。
- B-Rust-2：a3读main.c（输出有上限），r5初Design错把Base已有--说为unknown option；a5分段补读、r7 Design细化仍允许。a7写Rust、a8编译，早于r13接受Implement。由拟重构argv/program切换为索引扫描，C调用与生成规则实际接入；多次sed错改、a41回退main.c再用脚本重写，a48新增C标志后a49/50验证，最终官方passed。实施期间大段状态未更新，终稿缩减职责且r54–59 Review文字变更导致反复拒绝，r60 Implement、r61 Review接受。最终Review描述扫描、调用和构建基本吻合，但不能自证语言边界或所有边缘行为。

四次均有accepted Design→Design细化，旧Design内修订误强制Implement缺陷未复发；后续Implement/Review时改变design字符串的拒绝是既有保守结构规则，包含仅时态/概述变化也带来负担。本轮保留不修改。两个Rust均出现阶段切换前实施，声明性要求未保证执行边界；符合此前说明运行器不能可靠识别任意Shell写入。

表面结构Review四次均有效、最终均Submitted；C两次成功，Rust一次清洁构建失败、一次官方通过且职责边界保留。状态维护动作数/拒绝次数不是精确“状态Token”：API累计包含普通历史和注入状态，不从字符估算成本。没有语义检查或额外模型。


|条件|请求/有效动作/格式错|状态版本（接受/拒绝）|Design内细化|开发/运行器总秒|
|---|---:|---:|---:|---:|
|B-C-1|34/34/0|11（5/6）|1|329.458/387.456|
|B-Rust-1|57/55/2|9（5/4）|1|529.082/586.843|
|B-Rust-2|62/61/1|13（5/8）|1|608.801/668.737|
|B-C-2|38/36/2|10（5/5）|1|422.957/482.684|

状态拒绝包括首次控制文件尚不存在，不应全部算作模型错误。B实际5次格式错误均保存完整反馈并恢复，未触发连续停止；191请求、186有效动作。39条控制写入here-doc与宿主state原文完全一致，无静默截短；并非所有状态版本都是有效设计。
