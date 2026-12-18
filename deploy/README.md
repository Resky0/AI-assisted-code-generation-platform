# Docker 运行与配置说明

在项目根目录执行命令，Docker Desktop 请选择 Linux 容器。当前实现启动四个服务，默认只有本机的 [http://127.0.0.1:8080](http://127.0.0.1:8080) 可以访问。首次启动使用独立空库和命名卷，不会导入原数据库或宿主机的 `tmp` 目录。

## 1. 启动和停止

首次使用先复制 [变量模板](./.env.example)。如果已有 `deploy/.env`，保留现有文件。

```powershell
# Windows PowerShell
if (-not (Test-Path -LiteralPath deploy/.env)) {
    Copy-Item -LiteralPath deploy/.env.example -Destination deploy/.env
}
```

```bash
# Linux
test -f deploy/.env || (umask 077 && cp deploy/.env.example deploy/.env)
```

填写 `deploy/.env` 的 **MYSQL_ROOT_PASSWORD、MYSQL_PASSWORD、REDIS_PASSWORD、AI_API_KEY**。前三项使用三组独立随机密码。选择与密钥匹配的模型地址和名称。请勿将真实密钥写入模板或上传到仓库。[本目录的 Git 忽略规则](./.gitignore) 已排除 `deploy/.env`。

```bash
# 先校验必填变量和 Compose 结构，避免输出完整的密钥配置
docker compose --env-file deploy/.env config --quiet

# 构建镜像并等待四个服务通过健康检查
docker compose --env-file deploy/.env up -d --build --wait

# 检查状态和日志
docker compose --env-file deploy/.env ps
docker compose --env-file deploy/.env logs --tail=100 backend frontend
```

在浏览器打开 [平台首页](http://127.0.0.1:8080/) 和 [后端健康接口](http://127.0.0.1:8080/api/health/)。健康接口应返回包含 `ok` 的 JSON。再分别测试注册登录、流式生成、Vue 构建、预览、发布和截图。完整验收表见[部署方案](../Docker部署方案.md)。

```bash
# 临时停止，保留容器
docker compose --env-file deploy/.env stop

# 再次启动，或在修改 .env 后重新加载环境变量
docker compose --env-file deploy/.env up -d --wait

# 移除本项目的容器和网络，保留命名卷
docker compose --env-file deploy/.env down
```

**保留业务数据时不要带 `down -v`。** 修改源码或前端构建变量后需要重新执行带 `--build` 的命令。只修改挂载的 YAML 或 Nginx 文件时，可以用 `docker compose --env-file deploy/.env up -d --force-recreate --wait backend frontend` 让两个服务重新加载配置。

## 2. 每份文件的作用

| 文件 | 作用 |
|---|---|
| [根目录 Dockerfile](../Dockerfile) | Maven 和 JDK 21 打包 Spring Boot。运行阶段以 Node.js 22 为基础，补齐 Java 21、Chromium、驱动、中文字体和 curl |
| [后端 .dockerignore](../.dockerignore) | 白名单仅允许 POM、Java、Mapper XML、提示词。排除本地配置、生产备份、旧 JAR、驱动文件和用户生成的项目 |
| [前端 Dockerfile](../yu-ai-code-mother-frontend/Dockerfile) | 用 `npm ci` 按锁文件安装依赖，`npm run build` 做类型检查并打包。最终镜像只保留 Nginx 和静态文件 |
| [前端 .dockerignore](../yu-ai-code-mother-frontend/.dockerignore) | 只传递必要源码、构建配置和 `.env.production`，跳过本地依赖与旧产物 |
| [compose.yaml](../compose.yaml) | 定义四个服务、端口、运行变量、依赖、健康检查、网络和数据卷 |
| [application.yml](./application.yml) | 只读挂载给 Spring Boot，配置数据源、Session、模型、COS、发布域名。不会加载原 `src/main/resources/application*.yml` |
| [nginx/default.conf](./nginx/default.conf) | 提供平台前端、反向代理和已发布网站。使用 Docker 内部 DNS 更新后端地址 |
| [.env.example](./.env.example) | 仅含示例值和变量名。复制成 `deploy/.env` 后供 Compose 读取 |

### 镜像构建与进程

- `FROM ... AS build` 和 `COPY --from=build` 将编译环境与运行环境分离。`RUN --mount=type=cache` 复用 Maven 和 npm 下载缓存，需要启用 BuildKit。后端打包跳过测试，镜像构建不代表业务测试通过。
- `WORKDIR /app` 决定代码中的 `user.dir`，生成和发布目录都相对它计算。`USER node` 使用普通用户运行 Java 和 npm，`init: true` 负责回收子进程。`ENTRYPOINT` 直接启动 JAR。`EXPOSE` 标明容器端口，只有 Compose 的 `ports` 会向宿主机发布端口。
- 浏览器与驱动由同一 Debian 仓库安装，软链接适配 Java 中的 `src/main/resources/chromedriver-linux64/chromedriver`。`SE_OFFLINE` 避免 Selenium Manager 在线获取驱动。`NPM_CONFIG_AUDIT` 和 `NPM_CONFIG_FUND` 关闭运行时额外的审计请求和赞助提示，仍会执行项目的安装、构建脚本。
- Java 运行时需要 Node.js。平台前端镜像的 npm 只负责平台自身，用户生成的 Vue 项目由后端在 `/app/tmp/code_output` 中执行 `npm install` 和 `npm run build`。

## 3. 环境变量与 Spring Boot 配置

| 变量 | 作用和填写方式 |
|---|---|
| `MYSQL_ROOT_PASSWORD` | MySQL 初次初始化管理员密码，仅传入 MySQL 容器 |
| `MYSQL_PASSWORD` | 数据库业务账号 `app` 的密码，同时提供给 MySQL、后端和数据库就绪检查 |
| `REDIS_PASSWORD` | Redis 默认用户密码，同时供后端和 `redis-cli` 检查使用 |
| `WEB_BIND`、`WEB_PORT` | 宿主机监听地址与端口，默认为 `127.0.0.1:8080`。服务器上可让 HTTPS 网关转发至该回环端口 |
| `PUBLIC_ORIGIN` | 发布链接的外部地址，如 `https://aicode.example.com`，不含结尾斜杠和 `/dist`。修改访问端口时同步修改 |
| `AI_BASE_URL`、`AI_MODEL`、`AI_API_KEY` | OpenAI 兼容接口的基础地址、模型名和密钥。普通、流式、推理、路由四类模型默认共用一个服务，按供应商实际支持的模型填写 |
| `AI_REASONING_MODEL` | 专供推理式流式生成使用，留空时沿用 `AI_MODEL`。百炼北京入口可将 `AI_MODEL` 设为 `deepseek-v4-flash-0731`，将 `AI_REASONING_MODEL` 设为 `deepseek-v4-pro`。请确保密钥和地址属于同一服务商和地域 |
| `COS_HOST`、`COS_BUCKET`、`COS_REGION` | COS 访问域名（含协议，无末尾斜杠）、完整桶名和地域 |
| `COS_SECRET_ID`、`COS_SECRET_KEY` | COS 访问凭据。留空时用占位值满足客户端初始化，异步上传不能成功。代码仍会尝试截图和上传 |
| `PEXELS_API_KEY`、`DASHSCOPE_API_KEY` | 分别用于图片检索和图像生成。留空时相关功能不可用 |

`--env-file` 指定 Compose 的变量来源。`${VAR:?提示}` 要求非空，`${VAR:-默认值}` 提供默认值，`$$` 保留美元符号供容器内的 shell 展开。若密码包含 `$` 或 `#`，在变量文件中用单引号包裹。宿主机同名环境变量可能覆盖变量文件。容器环境变量对拥有 Docker 管理权限的人可见，不要分享完整的 `docker inspect` 或已展开的 Compose 配置。

`SPRING_PROFILES_ACTIVE=prod` 激活生产 Profile，`SPRING_CONFIG_LOCATION` 将配置来源指定为 `/app/config/application.yml`。该文件使用容器网络内的 `mysql:3306` 和 `redis:6379`，固定库名 `yu_ai_code_mother`。JDBC 使用上海时区，示例中的无 TLS 连接只用于本机隔离网络。外部数据库应使用受信任证书和加密连接。Redis 使用 0 号库，Session 和 Cookie 期限为 30 天，聊天记忆 TTL 配置为 3600。AI 成本控制沿用 [AiCostControlProperties](../src/main/java/com/resky/yuaicodemother/config/AiCostControlProperties.java) 的代码默认值。

## 4. 健康检查、网络和持久化

Compose 自动建立项目网络，服务通过服务名互访。`depends_on.condition: service_healthy` 让后端等待数据库和 Redis 就绪，再让 Nginx 等待后端。`interval` 是检查间隔，`timeout` 是单次时限，`retries` 是允许连续失败次数，`start_period` 给初始化预留时间。`restart: unless-stopped` 处理进程异常退出，健康检查失败本身不会让 Docker 自动重启进程。

| 服务 | 就绪条件 | 持久化 |
|---|---|---|
| MySQL 8.4 | 通过业务账号查询 `ai_model_usage` | `mysql_data` 保存数据库。只在空卷首次启动时执行 [建表脚本](../sql/create_sql.sql) |
| Redis 7 | 认证后 `PING` 返回 `PONG` | `redis_data` 保存 AOF 等数据 |
| Spring Boot | `/api/health/` 返回成功 | `code_output` 保存源码，`code_deploy` 保存发布结果，均可读写 |
| Nginx | `/healthz` 返回成功 | 只读挂载 `code_deploy`，通过 `/dist/` 提供发布网站 |

`:ro` 限制挂载为只读。命名卷由 Docker 管理，默认不会同步到工作区。已有数据迁移时须单独备份并导入数据库、源码和发布文件。修改 `MYSQL_PASSWORD` 或 `MYSQL_ROOT_PASSWORD` 不会更改已有数据库中的账号密码，需先按数据库流程变更账号，再同步变量。

## 5. 请求转发与常见问题

| 现象 | 检查位置 |
|---|---|
| 前端刷新报 404 | `location /` 通过 `try_files` 回退到 `index.html`。`/dist/` 单独匹配，缺少发布文件时不会回退到平台首页 |
| API 报 404 或 502 | `proxy_pass` 保留 `/api` 前缀，`backend:8123` 由 Docker DNS 解析。检查后端日志和 `/api/health/` |
| AI 输出一次性出现或中断 | `proxy_buffering off` 立即传递 SSE，`proxy_read_timeout 1200s` 限制相邻读取间隔。外层网关也应关闭响应缓冲并放宽超时。API 访问日志默认关闭，避免记录含提示词的 URL |
| 发布链接可以打开但没有封面 | 浏览器使用 `PUBLIC_ORIGIN`，容器内 Chrome 通过 `code.screenshot-host` 访问 `http://frontend/dist/{deployKey}/`。先在后端容器检查该路径能否返回 HTML，再核对 COS 上传权限和返回的图片地址 |
| MySQL 长时间不健康 | 检查初始化日志、旧卷中的密码与表结构。不要重复执行已包含 `generationStatus` 的迁移 |
| Vue 构建失败 | 查看后端日志、npm 仓库连通性、卷权限、可用内存和磁盘。运行期安装依赖和构建分别有 300 秒、180 秒超时 |

**公开访问前**，应把不可信的 npm 构建和截图放进独立受限环境，把生成网站、预览内容与平台登录页隔离到不同的源。当前部署保留项目原有的同容器构建和同源预览方式，适合个人或受控环境。

## 6. 本次验证范围

在 Windows Docker Desktop 的 Linux 引擎上使用临时 Compose 项目、空数据卷和独立测试账号验证，入口绑定到本机 18937 端口。AI 地址指向容器内的离线地址，未使用生产凭据。

- 两个镜像均构建成功，Nginx 语法检查通过，MySQL、Redis、后端、前端四个服务均达到健康状态。
- 通过 Nginx 访问前端路由和后端健康接口，测试用户注册、登录、携带会话再次读取用户信息均成功。
- 使用后端普通用户在两个代码卷内写入测试页，通过 `/api/static/` 和 `/dist/` 成功读取。Nginx 端实际写入被只读文件系统拒绝。
- Chromium 和 ChromeDriver 版本匹配，Chromium 无头模式生成了测试页面截图。重建后端后，预览与发布页面仍能访问。

后续验证中，Windows 本机和独立 Docker 环境均使用真实模型生成了单文件 HTML，确认 SSE、文件保存和页面预览正常。复杂 Vue 工程尚未完成同等测试。

封面修复已对一个已有发布页分步验证。先用镜像内的 Java Selenium 通过内部 Nginx 截图、压缩，再用 COS 客户端上传。匿名下载的 JPEG 与原图哈希一致，回填后应用详情接口返回相同地址。未重新发布该应用，未额外触发第二次上传。已有空封面不会因重启自动回填。
