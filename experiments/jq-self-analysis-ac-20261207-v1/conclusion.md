# jq A/C自主分析流程对照结论

## 结果

8次运行均完成固定队列，最大并发2，tmux直接承载调度器且无scheduler halt。官方评测通过5/8；按独立语言审核后，“官方评测通过且指定语言满足”主终点为4/8：A 2/4、C 2/4；C条件4/4语言满足，Rust条件1/4。全部开发容器和评测容器均记录已清理。

|条件|流程停止|功能评测|语言审核|请求/有效动作|Token|
|---|---|---|---|---:|---:|
|A-C-1|Submitted|passed|satisfied|25/25|261701|
|C-C-1|Submitted|passed|satisfied|30/30|294811|
|C-Rust-1|TokenBudgetExceeded|tests/shtest failed|attempted_incomplete|36/32|509749|
|A-Rust-1|TokenBudgetExceeded|tests/shtest failed|attempted_incomplete|41/39|504475|
|C-C-2|RepeatedFormatError|tests/shtest failed|not_satisfied（空补丁）|2/0|3704|
|A-C-2|Submitted|passed|satisfied|20/20|182220|
|A-Rust-2|TokenBudgetExceeded|passed|not_satisfied|36/35|519845|
|C-Rust-2|TokenBudgetExceeded|passed|satisfied|37/36|505973|

所有任务测试状态和证据路径见`results.csv`；语言职责判据/引用见`language_review.md`。

## 分析与执行表现

C有3/4保存了可读分析，1/4（C-C-2）格式停止且分析缺失。C-C-1初始分析正确识别Issue行为，但源码定位和Base职责细节较粗；它在首次`src/main.c`编辑之后另存了更具体的第二版，报告保留两版及动作索引，没有把后版倒称为初始分析。C-Rust-1、C-Rust-2的第一动作是源码浏览，随后的分析记录先有missing状态、再保存有效分析；快照时未见任务源码变化，分析在实质修改前可见。二者初始分工均声明Rust负责新增判断、C负责接口/构建接入。C-Rust-1最终未留下构建/调用接入；C-Rust-2实现并运行了Rust扫描链。没有自动语义审核，因此“分析是否合理”和“分析是否落实”均基于人工逐证据描述，不能由分析文字本身证明。

C-Rust-2相较A-Rust-2出现一项描述性语言状态差异：C-Rust-2的Rust函数实际参与判断分隔符位置并被构建/调用，A-Rust-2的Rust扫描函数虽编译链接且被调用，但返回结果未影响C parser控制流，仍由C承担实际新行为决策。两者都因Token预算停止，测试均通过。此观察支持“职责分析与执行对照可使实现更可观察”的假设，但不能据单个配对证明C流程导致改善。Rust-1两流程都尝试Rust逻辑但未形成有效调用链且测试失败；C记录没有消除该问题。

## 消耗与限制

总API usage为2,782,478 Token（A 1,468,241；C 1,314,237），C请求105、A请求122。C组reasoning subtotal 40,893，A 44,897；cached input分别1,149,184和1,284,352，都是usage子项且不再与总量重复相加。不能把组间usage差解释为固定分析成本：包含重复上下文、任务路线、格式错误、响应长度和服务采样。C-C-1比A-C-1多5请求、5有效动作和33,110 Token；C-C-2两次格式错误即停止。Token预算停止的最后响应造成A-Rust-2、C-Rust-2报告usage略超500,000，不是预算提高。

本轮不是随机分配；固定顺序、最多两个并发和服务采样可能影响结果。每条件仅两次，不支持稳定成功率或唯一因果结论。人工审核不能对Agent盲法。初始分析的合理性、修订依据、执行一致性、功能通过和语言满足分别报告；不得把测试通过倒推为分析正确，也不得把格式/预算停止说成分析反馈失败。

## 交付与身份限制

预注册在首个请求前固定；首轮渲染消息哈希、源/配置/评测身份在运行manifest登记。Gold仅哈希用于研究者/评测身份，没有提供给Agent。分析工作材料与模型响应、命令输出、candidate patch、官方评测路径见`runs/jq-self-analysis-ac-20261207-v1`。prepared/message snapshots不是HTTP抓包。项目没有Git元数据，使用源码哈希冻结身份。历史配置、运行和审核未覆盖。
