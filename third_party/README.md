# 第三方来源

mini-SWE-agent，https://github.com/SWE-agent/mini-swe-agent ，v2.4.6，commit `a83fcae82d2a08f0ee0c688f9d137b3566c097f8`，MIT。vendor包含该提交src、pyproject、README和LICENSE。原安装Python源码与该提交一致；差异仅安装包不带部分README，无生产Python本地修改。迁移未修改vendor。模型适配及流程在scripts中，以组合/子类方式实现。

其他依赖来自requirements.lock，各包保留其上游许可，不视为自有代码。任务上游许可证尚未系统确认，故不包含任务实现/补丁内容。Dockerfile仅配置准备步骤；其基础镜像、系统包、Kotlin等仍遵守各自许可，镜像/编译器不随Git分发。

配方中保留的小型公开MIT依赖：`environments/axios__axios-5316/supplement/formdata-node` 5.0.0（Nick K.）及`node-domexception`（Jimmy Wärting），均附原package元数据与MIT license。它们属于外部环境依赖，不是研究自有实现。Rust工具链没有提交。
