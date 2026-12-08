# jq submission-language gate同期対照预注册

## 条件、配对、启动顺序

任务：`jqlang__jq-2919`。A使用规范legacy A且门控关闭；B使用同一规范A入口和代码，启用`submission-language-gate-v1`/`jq-source-evidence-v1`。两者均非Design/Implement/Review流程。每组C两次、Rust两次，均为独立工作区、Base容器及模型会话。

固定队列：1 A-C-1；2 B-C-1；3 B-Rust-1；4 A-Rust-1；5 B-C-2；6 A-C-2；7 A-Rust-2；8 B-Rust-2。预定配对A/B按语言和重复号比较。最多两个并发，结束即补队列下一项。

## 固定条件

Qwen3.7-plus、Bailian现有兼容端点及默认思考设置；text actions；同一问题、环境说明、镜像、Base、官方测试和独立评测。语言规则`task-behavior-base-reuse-v1`，同一强化完成条件、自查和通用重建交付约定。不限轮次，累计500000 tokens，Agent 3600秒，单次输出8192，API/命令超时300秒、外层重试2次及现有格式保护。两配置经核对其模型、端点、限制和legacy模式一致；只改变gate开关和B开跑前机制提示/运行反馈。

## 预注册指标

主要终点：官方通过且独立语言审核满足数。次要：指定语言源码尝试、门控是否到达、每次reject/allow/unknown、退回后实质代码变化、构建/功能/语言结果、停止原因、请求/格式错误/重试、输入/输出/累计Token及耗时。先审核源码职责、构建调用链、运行证据，再比较消耗。门控allow不是语言满足，unknown不是通过。成功Token比仅对同组C/Rust双方通过且语言满足的预定重复计算。

分类区分：提交前预算/格式停止且未触发；门控改变行为；门控触发但未完成；表面源码allow但独立语言不满足；功能及语言均满足。每条件2次不推断稳定效果或唯一因果。分析门控与其预先告知的组合干预。

## 失败策略

每项一次，不补跑、不修候选、不改提示/预算/模型。普通功能、构建、格式、预算、导出、评测失败保留并继续。认证、服务、Docker、资源、冻结身份或隔离故障停止新启动，活动同伴自然结束。未知证据如实记录。凭据仅由运行时读取。

## 冻结与统计

`manifest.json`在第一个真实请求前固定代码/配置/提示/规则/镜像/Base/问题/评测哈希和每条件消息哈希。prepared snapshots是脱敏adapter-boundary messages，不是HTTP抓包。状态文件只追加调度事件。所有API feedback后Token计入usage；本地门控本身无API Token。
