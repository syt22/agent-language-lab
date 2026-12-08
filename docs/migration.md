# 迁移与继续开发

新仓库独立于原implementation_pilot，未修改服务器其他入口。原目录继续保存历史档案，不自动迁移正在使用的调用方。

生产链：scripts/run_agent.py → agent_models/agent_environment/agent_deadline → DefaultAgent或DesignStateAgent/AnalysisRecorder → workspace_runner导出/隔离评测 → run_baselines日志解析。外部依赖只有明确声明的任务材料、Docker镜像/缓存、凭据及已安装固定依赖。筛选链分别位于tools/feature_screening、tools/task_materials、tools/multilang_feasibility，非运行时隐藏依赖。

保留：全部现行生产模块、关键Fixture、A/B/C及资源配置、环境配方、任务元数据、代表性独立批次的统计/审核派生件。归档：旧twenty-run调度器及某轮固定脚本，archive下仅供研究来源查阅，不作为将来规范入口。未迁移：venv、真实原始轨迹/候选、缓存/编译器/镜像、私有配置与凭据、未获许可的题面/补丁内容、旧Git历史。

迁移改动：任务路径解析与逐文件校验；输出根环境变量；Key从环境/外部文件；Fixture摆脱历史输出路径；通用batch和机械汇总入口。模型可见SYSTEM/语言/C/B协议原文未改。原上游Python源未修改。迁移source清单记录原始SHA，发布派生SHA不同明确标注，不声称原样冻结。

后续从本仓库main开发。新增干预独立配置/版本，先Mock验收；真实运行保留明确授权，不在普通安装/CI触发。LICENSE-PENDING.md需权利人处理后才能称为明确开源授权版本。
