# 安装与验证

使用Python 3.12、Git和uv。`bash scripts/install.sh`安装仓库内固定mini-SWE-agent和requirements.lock，再安装tools下三个本地包。`UV_OFFLINE=true`仅使用操作者预备的uv缓存；缓存不随Git提供。无缓存且索引缺少固定版本会失败，不换最新版。

设置`LAB_TASK_DATA_ROOT`后运行`.venv/bin/python tests/offline.py`。覆盖生产入口Mock、A/B/C、快照/响应/usage、解析/预算/异常、真实临时Git正负导出；不调用模型或Docker。`.venv/bin/python tests/docker_export.py`为可选无关README标记导出/重放，需要确切jq镜像，不执行官方测试。

测试日志中mode=real只表示生产分支被Mock传输覆盖，不代表真实调用。安装、CI不自动运行实验。清洁检出使用自身新venv，禁止链接旧site-packages；详见migration/validation.md。
