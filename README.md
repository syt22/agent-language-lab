# Agent Language Lab

用于研究代码Agent在指定实现语言下的功能完成、语言职责和端到端API消耗。本仓库是后续开发用代码库，保留已完成的SWE-bench Multilingual探索实验；后续研究方向仅为计划，不代表已实现能力。

核心基于 **mini-SWE-agent 2.4.6**（MIT，上游提交固定，见`third_party/`）。本项目新增的是规范文本适配、完整证据保存、A/B/C研究流程、资源策略、保守源码导出和隔离评测；不将上游Agent或任务源码算作自研。

## 安装与离线验证

需要Python 3.12、Git、uv；真实任务另需Docker及指定镜像。安装不会调用模型或启动任务。

```bash
bash scripts/install.sh
# 私有材料需按 tasks/private-material-index.json 布置并校验；仓库不含题面/Gold/测试补丁。
export LAB_TASK_DATA_ROOT=/absolute/path/to/private-inputs
.venv/bin/python scripts/verify_data.py --instance-id jqlang__jq-2919
.venv/bin/python tests/offline.py
```

离线安装使用`UV_OFFLINE=true bash scripts/install.sh`及预先准备的uv缓存；缓存不在Git内。完整历史版本锁见`requirements.lock`。没有缓存时需从包索引获取这些固定版本；不自动替换版本。详见[安装](docs/installation.md)。

## 流程与运行

- A：规范legacy，默认关闭B/C及提交语言门控。
- B：显式Design → Implement → Review，JSON当前状态及结构提交门槛；Design内细化修复保留。
- C：A加自主Markdown分析、版本与执行对照；不新增提交门槛。

CLI默认mock；任何真实模型请求都要求`--real --allow-real-model`。示例仅供操作者显式执行：

```bash
export LAB_RUN_ROOT=/absolute/path/to/runs
export LAB_API_KEY_FILE=/absolute/path/to/key
.venv/bin/python scripts/run_agent.py --run-dir "$LAB_RUN_ROOT/jq-A-1" \
  --instance-id jqlang__jq-2919 --implementation-language C \
  --agent-config config/agent.qwen.legacy-canonical-500k-v1.yaml \
  --runtime-policy config/runtime-policy.jq-ac-unlimited-v1.yaml \
  --action-mode text --real --allow-real-model
```

C替换为`agent.qwen.legacy-canonical-self-analysis-c-v1.yaml`；B替换为`agent.qwen.explicit-design-state-v1.yaml`。其他参数相同。不要把B与语言门控混称。原模型/提示/协议/预算语义见[流程](docs/workflows.md)。

批量调度先审查清单（默认只打印命令）：

```bash
.venv/bin/python scripts/batch.py --manifest tasks/queue.example.json --run-dir "$LAB_RUN_ROOT/new-round"
# 操作者显式授权后，可由tmux承载同一命令并追加 --execute --allow-real-model
.venv/bin/python scripts/summarize_results.py "$LAB_RUN_ROOT/new-round" --output /tmp/mechanical-results.csv
```

统计脚本只生成机械功能/usage结果，语言/分析质量须独立人工审核，不能自动填为satisfied。

## 内容导航

|目录|内容|
|---|---|
|`scripts/`|维护中的生产入口、适配器、导出/评测、离线Fixture|
|`config/`|无凭据A/B/C配置、固定镜像与策略|
|`tasks/`|十任务元数据、四任务子集、来源/哈希/获取说明|
|`tools/`|实际筛选、材料准备、可行性分析代码；无历史私有配置|
|`tests/`|生产Mock、Git正负例、可选无关Docker导出Fixture|
|`experiments/`|分批历史报告/结果的发布派生版本，不是原始证据|
|`archive/`|旧轮次包装器，供考古，不作为当前入口|
|`vendor/`|固定上游MIT代码，不含旧虚拟环境|
|`migration/`|迁移清单、源哈希、差异及验证记录|

[实验索引](experiments/README.md) · [数据来源与限制](docs/data.md) · [迁移说明](docs/migration.md) · [许可待决](LICENSE-PENDING.md)。

## 已知边界

四任务32次探索结果A/C按原口径为10/16、8/16，A有一项职责边界争议；见各批报告，不跨设置合并成功率。小样本、固定队列、服务随机性、成功子集和人工职责边界限制因果解释。累计Token不是首次通过成本。

公开仓库不含任务内容、原始响应或镜像/缓存。现有服务器可通过显式外部材料继续开发；完全公开复现仍受上游材料分发许可、历史数据修订与固定缓存可获得性约束，不能称为一键重现。自有代码发布许可待权利人决定，本仓库尚不是具有统一开源许可证的发行版。
