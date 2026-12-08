# 迁移验收结果

## 实际执行

- 新仓库独立venv，使用明确的uv缓存离线安装requirements.lock及三个本地包：通过，不使用原venv。
- `tests/offline.py`：通过。生产A入口+Mock传输、授权拒绝、快照失败阻断、B/C保存、围栏、预算/时间/异常、真实临时Git正负导出、32条结果一致性、工具模块帮助。
- `tests/docker_export.py`：通过。仅两个本轮确切jq镜像容器，README无关标记导出/重放，没有候选/官方任务测试；finally清理完成。
- 固定任务材料验证：四任务通过，使用显式外部私有数据副本。
- clean checkout `/tmp/agent-language-lab-clean-20261208` 从初始提交463f4ede85fcd9dafe9ce87b018289548b6a0266建立；公开安装命令离线执行、独立venv安装、核心offline全通过。上游模块位于clean自身venv，未隐式读取旧源码。
- 发布扫描无敏感值、外部symlink或>2MB文件；只打印位置/类别。记录见validation/release-scan.json。

初次迁移验证的历史输出路径、重复Fixture目录、非editable安装缺schema/prompt已修正，原始失败日志留在本地validation/local（不公开真实任务材料）。这些是迁移接线问题，不是生产研究结果。源文件哈希全部复核未变。

validation/日志是路径脱敏发布派生，`<CLEAN_CHECKOUT>`等表示实际路径替换，不声称与原日志字节相同。完整本地日志仍在/tmp及本地validation/local。最终元数据/文档修订后再做受影响检查，不重复官方基线。
