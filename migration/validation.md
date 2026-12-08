# 迁移验收记录

新仓库本地执行（非仅引用历史）：独立venv从固定锁/缓存安装；A生产入口+Mock传输、授权拒绝、发送前快照失败阻断；B/C循环与记录；文本围栏保真/格式恢复；时间/Token及异常；真实临时Git正负导出；32条结果身份和总Token核对；三个材料工具安装后--help。核心tests/offline.py最终通过。

无模型Docker Fixture：确切jq镜像，新目录/容器，仅README无关标记，生产导出及新容器重放通过；未运行官方测试。资源由Fixture finally清理。历史Base/Gold与跨语言环境验收仅引用，未重跑。

首次失败保留在外部本地validation/local：旧Fixture固定输出目录、安装包未打包schema/prompts、Fixture重复目录等均为迁移/样本路径问题，已在新仓库修正；不改变模型提示、任务规则或原源码。发布扫描发现工具链二进制后已排除；原项目无变化。

干净检出验证将在本地提交后执行并记录commit、安装及离线结果。没有创建remote或push。
