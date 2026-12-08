# 阶段校验修复与jq重复A/B结果

工具缺陷已按限定验收消除：只在Design→Design完善design时豁免强制Implement/修订原因分支。历史反例及真实框架Mock Fixture通过；首次Design、直接Review拒绝、进入实现后修订原因、Review失效、语言/字段/长度/有界读取/符号链接、状态保存、Token/时间和提交门槛保留。legacy离线通过。状态转换表见transitions.md；唯一生产diff见validator.diff。原逻辑的其他允许转换没有顺带改动，未增加语义检查器。

## 新实验

8次各一次，固定顺序，最大并发2；调度器由tmux jq-ab-design-fix-v1实际承载。全部完成，无补跑、额外探针或系统性停止。四份完整提示及两份配置与原轮逐字一致；首个prepared messages亦逐字核对通过。workflow提示版本不变，补丁版本design-refinement-stage-fix-v1及代码哈希单独冻结，不冒充旧身份。

|组|官方通过|通过且语言满足|主要结果|
|---|---|---|---|
|A legacy|2/4|2/4|两个C通过；两个Rust缺清洁构建规则，尝试未完成|
|B 修复流程|1/4|1/4|C-1连续格式错误；C-2通过；Rust-1尝试未完成，Rust-2职责不满足；两个Rust均缺清洁构建规则|

总计3/8官方通过且语言满足。1次目标测试断言失败（B-C-1空候选），4次incomplete_tests（构建未完成，不能当目标测试断言失败）。全部候选成功导出；无导出或评测执行器异常。停止：Submitted 4、TokenBudgetExceeded 3、RepeatedFormatError 1。语言分类：satisfied 3、attempted_incomplete 3、not_satisfied 1、insufficient_evidence 1。

总232请求，已知累计API Token 2935442，无未知usage运行，API重试0。输入/输出、reasoning/cache子项、耗时范围与路径见results.csv。最终Token包括停止前全部上下文、规划、状态和恢复；响应返回后超预算则保存usage并抑制动作，因此部分累计数超过500000，未提高预算或执行超限动作。reasoning/cache不重复加总，不把总量当首次通过成本。

B-Rust-2 state-0002→0003在Design内完善设计（原因none）被接受，之后再进入Implement；本轮1次有效Design修订，0次该阶段被错误要求Implement。另有进入Implement或Review时改变design的正常拒绝反馈，逐版本及请求负担见results.csv和language_and_workflow_review.md。结构接受不代表职责正确。

两个B-Rust运行都在Design接受后、正式切Implement之前写入了Rust源码，违反Agent应遵循的声明性边界；运行器未宣称能识别任意Shell修改。B-Rust-1最终Rust承担程序选择谓词，清洁构建不完整；B-Rust-2 Rust扫描marker位置，但新增程序选择与解析状态决策仍在C，状态未及时修订，最终亦无Review。B-C-2有效Review后仅提交，没有再修改实现；描述主要与C补丁相符。缺构建规则、职责错误、陈旧状态及未遵守阶段边界均为本轮任务结果，未替Agent修复。

## 限制及停止

同语言同重复号A/B全表和修复前后B描述性比较见paired_comparison.md。没有同流程C/Rust预定配对双方通过且语言满足，故不计算成功实现成本比。低Token的格式失败不构成效率改善。修复前后不是同次运行，每条件仅两次，受服务随机性、并发和时序影响，不能将全部表现差异归因于校验器，也未观察到可据此宣称的稳定完成改善。

冻结文件、请求快照哈希及最终证据完整性检查通过。全部8个工作容器及8个评测容器记录清理成功，另核对本轮保存的容器ID不存在；没有操作其他资源。证据、失败及诊断保留。旧候选/轨迹/提示/结果/清单未改写。本轮完成并停止，不开展新干预或追加实验。
