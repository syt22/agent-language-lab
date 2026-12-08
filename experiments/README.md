# 分批历史研究索引

这里是发布派生版本：将机器绝对路径变为`archive://`引用，不是原始字节副本；原始来源SHA和派生SHA见migration。原始全量证据仍在外部历史档案。各批结果不合并为统一成功率。

- jq-workflow-ab-20261204-v1：显式B阶段首次8次。
- jq-workflow-ab-design-fix-20261204-v1：Design内细化校验修复后8次。
- jq-submit-gate-ab-20261206-v1：A+必要源码门控8次，这里的“B组”不是阶段B；只读复核jq-submit-gate-report-review-v1纠正暴露分母及职责歧义。
- jq-self-analysis-ac-20261207-v1：C自主分析首次8次，500000上限。
- jq-ac-runtime-unlimited-20261207-v1：不限累计Token8次，旧解析器。
- jq-ac-fence-fixed-20261208-v1：共同新解析器8次。
- jq-b-aligned-20261208-v1：同技术设置补B4次，分批非随机。
- jq-c-c-single-rerun-20261208-v1：独立单次复跑，未替换原C-C-2。
- four-task-ac-unlimited-20261208-v1：四任务32次，功能/语言/分析独立审核。

CSV是机械usage/官方结果加人工语言列的混合报告。`scripts/summarize_results.py`仅重建机械部分，不能重建人工职责判定；人工审核应保留版本、引用和歧义。代表性全链条公开示例使用离线合成材料，位于examples/synthetic-case，不复制许可未明的真实题面或候选。
