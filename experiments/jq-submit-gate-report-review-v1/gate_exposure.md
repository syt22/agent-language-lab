# 门控暴露与事件统计复核

按本轮运行配置，A的`submission_language_gate.enabled=false`；B启用`jq-source-evidence-v1`。因此“门控未触发”只用于已经开启门控但未到检查点的B运行，不能用于A。

|范围|条件|数量|事件|停止与功能结果|
|---|---|---:|---|---|
|全部运行|A门控关闭|4/8|检查0，反馈0|C两项Submitted且评测passed；Rust-1、Rust-2均TokenBudgetExceeded，评测分别passed和incomplete_tests，故不能把passed写成正常提交|
|全部运行|B门控开启但未到提交检查|2/8|B-Rust-1、B-Rust-2|前者TokenBudgetExceeded、评测tests/shtest失败；后者RepeatedFormatError、评测tests/shtest失败|
|全部运行|B实际到达检查|2/8|B-C-1 allow 1次；B-C-2 allow 1次|二者均Submitted、评测passed；没有reject、unknown或检查异常|
|全部运行|实际收到reject反馈|0/8|0|无退回后继续开发的运行|

正确分母是B开启组4次：其中2次到达检查（allow 2/2），2次未到；A另有4次且门控关闭。以全部8次为覆盖分母时，门控实际检查2/8，reject反馈0/8。门控到达时机与各run的agent结果、gate事件JSON和评测结果相符。

本轮没有reject反馈，无法估计退回后修正效果。两次allow只说明必要源码证据检查放行；不能据此认定整个检查器有效或无效，也不能认为语言合规。6项未到检查的运行没有收到门控反馈，不可描述为“反馈后仍不遵循”。
