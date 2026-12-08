# 调查及保留范围

已读取祖先目录和项目约定，未找到作用于本项目的AGENTS.md。上游vendor未改，其AGENTS约定仅用于上游开发参考。

保留生产链：run_agent、agent_models、agent_environment、agent_deadline、agent_runtime_policy、agent_self_analysis、agent_workflow、agent_text_actions、submission_language_gate、workspace_runner、run_baselines及preact parser。规范A为默认，B/C仅独立配置，真实授权不放松。Python依赖从固定版本与vendored上游安装。

目录外三套自有工具已迁移源码、schema/prompt、测试及无凭据示例。其旧真实模型筛选调用不属于本次验收；普通核心离线/CI不触发。它们的资源随包分发，修复原先非editable安装时找不到schema/prompt的问题，不改变筛选提示。

归档旧twenty条件调度及四任务临时准备/报告脚本；后续使用scripts/batch.py通用显式清单，不依赖旧round目录、硬编码路径或旧全局变量。历史报告以archive://路径派生保存，未重新解释失败或改统计。

不迁移：真实题面/Gold/test patch/任务代码与候选，完整真实请求轨迹、Docker镜像、工具链压缩包、venv、缓存、Key、git历史。任务清单/哈希/获取限制保留。历史完整原始材料外置。

发布扫描首次发现environment配方目录含整套Rust工具链。已从新树/暂存排除并记录not redistributed（原始文件未删除）；Git没有包含该内容的提交。当前374+个文本文件最大约220KB，不含真实任务补丁、Key或外部符号链接。
