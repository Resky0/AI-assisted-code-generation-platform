# 生成任务升级说明

本版本适用一个后端实例，依赖 MySQL 8 和持久化 Redis。不要让新旧服务共用数据库同时生成。旧的 GET 生成接口已移除，前端与后端需同时升级。

## 上线前

1. 暂停新任务，等活动任务结束。备份业务库、Redis、源码卷和发布卷。先在隔离环境验证还原，再核对备份和实际文件。
2. 新库使用 `sql/create_sql.sql`。已有数据库先确认 `app.generationStatus` 和 `ai_model_usage` 存在，再在正确的业务库上执行 `sql/migration/20261218_generation_task.sql`。该脚本仅新建任务表。旧库没有前两项时先按 [Docker 说明](README.md) 处理前置迁移。

3. 确认前端及外层反向代理允许长连接。用合成提示词核对预览、发布与截图。发布时记录 Git 提交、实际运行的前后端镜像 ID 及挂载配置版本。CI 摘要记录构建提交与本地镜像 ID，未经仓库推送的镜像没有注册表摘要。

## 调用与恢复

登录后向 `/api/app/{appId}/tasks` POST JSON 正文。字段为 message 和 requestKey（8 至 80 个 ASCII 字母、数字、下划线或短横线）。相同应用、用户和幂等键只启动一次。刷新时 GET `/latest`，使用快照中的 taskId 和 seq 订阅 `/{taskId}/events?after={seq}`。Last-Event-ID 优先。delta 按序追加，snapshot 和 terminal 使用完整内容替换。每个活动任务最多缓存最近 256 条增量，数据库保留任务快照、终态和幂等键。

断开订阅不会释放许可或停止计量。所有者或管理员可 POST `/{taskId}/stop`。Vue 工程在构建阶段显示 BUILDING，构建成功且存在 dist/index.html 后才标记 READY。后端重启将旧活动任务标为 INTERRUPTED，不自动重放工具。最近一次快照之后未保存的少量内容可能丢失。需要扩展为多实例时应先提供跨实例任务路由及租约，当前启动恢复只适用于单实例。
