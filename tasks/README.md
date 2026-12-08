# 任务集版本与获取

config/tasks.json：十任务实验集ten-task-v1，保留instance_id、repo、Base、原/候选语言、domain及筛选来源。four-task-v1.json是其中固定jq/bat/coreutils/gson子集，不把300条原集、40条材料候选、十任务及四任务混成一个数据集。

原数据集修订/哈希见dataset_manifest.json；筛选与材料工具代码在tools/，历史配置不复制。逐任务来源文件及SHA见private-material-index.json。原题面、Gold、官方test、task_record、可行性分析均留在外部。获取固定raw后可运行：

```bash
.venv/bin/python scripts/prepare_task_data.py --dataset /path/fixed.parquet --output /path/new-private-inputs
```

它只抽取能与现有哈希一致的材料；task_record以及派生筛选记录无法仅凭parquet精确重建，须按索引从原受控档案获取。文件按source path相对布局放置，另在<instance_id>/下放task_record.json/test.patch/eval_script.sh/gold.patch供评测。缺失报错，不使用其他版本。

每任务镜像摘要/父镜像/环境配方见config/experiment_images.json及environments/。一些Dockerfile引用外部toolchains/dependency_cache；这些大文件未提交，必须由原来源获取并验证原SHA。仅镜像摘要不是完整公开复现。环境与Base/Gold验收为历史已有证据，索引在各experiments原manifest；迁移仅跑了无关导出Fixture，没有重跑官方基线。

许可证：mini-SWE-agent MIT已确认；任务项目通常各有许可证，但本次未验证所有固定Base的完整许可/数据集再分发条款，不自行断言授权。因此本目录仅元数据，明确不授予其上游内容许可。
