# 外部数据、输出和凭据

仓库根由代码位置确定；任务根必须显式`LAB_TASK_DATA_ROOT`，无旧目录回退。config/tasks.json中材料相对此根；加载时逐项SHA校验，缺失/越界/不匹配即失败。`LAB_RUN_ROOT`优先于默认仓库runs，CLI --run-dir必须在其内。Gold、官方test patch只交给评测，Agent只收到题面与公共环境说明。

凭据优先：配置api_key_env（LAB_API_KEY）→LAB_API_KEY_FILE→配置外部api_key_file。示例不含Key或开发者路径。mini-SWE-agent上游会读取全局.env；建议显式设置MSWEA_GLOBAL_CONFIG_DIR到独立空目录，离线验收采用此方式。

本次服务器独立数据副本：`/data2/shiyutang/agent-language-lab-private-inputs-v1`。这是受控外部数据，不是随Git交付的内容，可搬到任意目录。索引tasks/private-material-index.json列预期哈希和档案来源；所有源文件不改。

原数据SWE-bench/SWE-bench_Multilingual，历史修订仅显示846e647（未记录完整commit），原raw和处理parquet哈希分别记录。不能假定最新版与它相同。prepare_task_data.py从操作者提供且SHA匹配的parquet抽取原题面/补丁；task_record、可行性报告等必须从固定档案补齐。无法取得就明确失败，不捏造版本。

题面/Gold/test patch/上游任务源码/模型完整真实响应/镜像与缓存的再分发许可尚未确认，故不进入公开Git。只交元数据、哈希和获取步骤；使用者须核对数据集卡与每个固定Base的LICENSE。现有Dockerfile不等于完整可复现：依赖缓存和某些父镜像需要外部取得，见tasks/README.md。

已有授权档案的完整导入入口：`.venv/bin/python scripts/import_private_data.py --archive-root /path/to/research-archive --output /path/to/new-private-inputs`。archive-root对应历史SWE-B-M根；逐文件核对全部源SHA后才写出，不读取旧代码。随后设置LAB_TASK_DATA_ROOT运行verify_data.py。parquet抽取只是部分恢复方案，不取代固定task_record与筛选记录。
