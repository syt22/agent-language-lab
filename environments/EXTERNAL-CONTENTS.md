# 外部构建上下文

配方保留原行为，不将第三方工具链混为项目源码。
- jq Dockerfile的COPY rust需外部Rust 1.81.0工具链，置于忽略的environments/jqlang__jq-2919/rust/。旧文件哈希见migration/sources.json，仅作为外部身份，不宣称公开档案完整可获得。
- Gson依赖固定Kotlin 1.6.21及Maven缓存，未提交；manifest SHA见config/experiment_images.json。缺失时不自动替换版本。
- 所有基础镜像需另行核对获得方式与许可。Dockerfile不等于完整离线镜像和缓存可重现。
