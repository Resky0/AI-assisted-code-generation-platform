# AI 代码生成平台 Docker 部署方案

推荐采用 **Dockerfile + Docker Compose + Nginx** 在一台 Linux 服务器上部署。前端和后端各自构建镜像，MySQL 和 Redis 使用官方镜像或复用现有服务。初期适合个人演示和受控访问，公网开放前需要隔离不可信构建任务和用户生成的网站。

> **部署入口**　请先看 [Docker 运行与配置说明](./deploy/README.md) 和 [compose.yaml](./compose.yaml)。本文保留设计思路和可选的宿主机目录方案。实际实现使用 Docker 命名卷、单独的 [容器配置](./deploy/application.yml) 和 `deploy/.env`，默认入口为 `http://127.0.0.1:8080`。

项目有三个直接影响部署的特点。

- 后端在运行期间调用 npm，构建用户通过 AI 生成的 Vue 工程。
- 封面截图依赖浏览器和固定文件路径下的 ChromeDriver。
- 生成源码与发布网站存放在本地文件系统。容器重建后，用户仍需编辑、下载和访问这些文件。

## 一、整体部署架构

```text
                      用户浏览器
                          │
                     HTTPS / HTTP
                          │
                 ┌────────▼────────┐
                 │      Nginx      │
                 │     80 / 443    │
                 │  Vue 前端资源    │
                 │  API 反向代理    │
                 │  用户发布的网站  │
                 └────────┬────────┘
                          │ /api
                 ┌────────▼────────┐
                 │   Spring Boot   │
                 │      8123       │
                 │     Java 21     │
                 │  Node.js + npm  │
                 │    Chromium     │
                 │   ChromeDriver  │
                 └───┬────┬────┬───┘
                     │    │    │
            ┌────────┘    │    └──────────┐
            ▼             ▼               ▼
       ┌─────────┐  ┌─────────┐   ┌─────────────┐
       │  MySQL  │  │  Redis  │   │ 外部服务     │
       │   3306  │  │   6379  │   │ AI 模型      │
       └─────────┘  └─────────┘   │ 腾讯云 COS   │
                                  │ DashScope   │
                                  │ Pexels      │
                                  └─────────────┘
```

| Compose 服务 | 技术 | 用途 | 自建镜像 |
|---|---|---|---|
| `frontend` | Nginx + Vue | 前端页面、反向代理、用户发布的网站 | 是 |
| `backend` | Java 21 + Node.js + Chromium | 业务接口、AI 生成、构建、截图 | 是 |
| `mysql` | MySQL 8.x | 用户、应用、对话历史、模型用量 | 否 |
| `redis` | Redis 7.x | Session、对话记忆、限流、缓存 | 否 |

四个容器由 Docker Compose 统一管理。仅让 Web 入口对外提供服务，后端和数据库通过内部网络通信。

如果已有 MySQL、Redis 或云数据库，可以只部署前后端两个容器。此时使用现有服务的可达地址、端口和凭据，并相应移除 Compose 内部数据库依赖。如果已有宿主机 Nginx 或其他网关负责 HTTPS，可将前端容器映射到回环地址的空闲端口，由宿主机网关转发。

## 二、Dockerfile 和 Docker Compose 的职责

| 文件 | 作用 |
|---|---|
| `Dockerfile` | 定义单个镜像的构建步骤、运行依赖、工作目录和启动命令 |
| `compose.yaml` | 编排服务、网络、端口、数据卷、启动条件和重启策略 |
| `nginx.conf` 或 `default.conf` | 处理前端路由、API 代理、SSE 和已发布网站的静态资源 |
| `.dockerignore` | 将不需要的文件从 Docker 构建上下文中排除 |
| `.env` | 提供 Compose 变量，真实值仅在部署环境保存 |

后端 Dockerfile 负责准备 Java、Node.js 和浏览器环境。Compose 负责指定数据库连接、容器间通信、持久化目录和服务启动顺序。

准备好 `deploy/.env` 后，可以在 `compose.yaml` 所在目录执行以下命令。

```bash
docker compose --env-file deploy/.env up -d --build
```

## 三、建议的项目目录结构

实际文件和职责见[运行说明](./deploy/README.md)。下图展示主要文件位置，真实密钥请保存在部署机的 `deploy/.env` 中。

```text
yu-ai-code-mother/
├── src/
├── sql/
├── pom.xml
├── Dockerfile                   # 后端镜像
├── .dockerignore                # 后端构建排除规则
├── compose.yaml                 # 容器编排
├── deploy/
│   ├── nginx/
│   │   └── default.conf         # Nginx 站点配置模板
│   └── .env.example             # 仅含变量名和示例值
└── yu-ai-code-mother-frontend/
    ├── src/
    ├── package.json
    ├── package-lock.json
    ├── Dockerfile               # 前端镜像
    └── .dockerignore            # 前端构建排除规则
```

建议使用项目根目录作为后端构建上下文，前端子目录作为前端构建上下文。将站点配置从服务器挂载到 Nginx 的 `/etc/nginx/conf.d/default.conf`，这样前端镜像无须复制构建上下文之外的文件。

## 四、后端 Dockerfile 设计

### 4.1 运行依赖

根据 [pom.xml](./pom.xml) 和后端源码，建议按下表准备镜像。Java 和 Spring Boot 版本来自项目，其余版本为部署选型建议。

| 依赖 | 版本或要求 | 用途 |
|---|---|---|
| Java | 21 | Spring Boot、虚拟线程 |
| Spring Boot | 3.5.10 | 后端框架 |
| Maven | 3.9.x | 编译和打包 |
| Node.js | 22.x，建议 22.12 或更高的 22.x 版本 | 构建 AI 生成的 Vue 工程 |
| npm | 随 Node.js 安装 | 安装依赖、执行构建脚本 |
| Chromium | Linux 版 | 无头浏览器截图 |
| ChromeDriver | 与浏览器版本匹配 | Selenium 驱动 |
| 中文字体 | Noto CJK 等 | 避免截图中的中文缺字 |

### 4.2 多阶段构建

```text
阶段一  Maven + JDK 21
  ├── 复制 pom.xml，下载 Maven 依赖
  ├── 复制已排除敏感配置的项目源码
  ├── 编译 Java 源码
  └── 打包 Spring Boot JAR
              │
              ▼
阶段二  Java 21 运行环境
  ├── 安装 Node.js、npm
  ├── 安装 Chromium 和匹配的 ChromeDriver
  ├── 安装中文字体
  ├── 复制 JAR，准备目录和驱动软链接
  ├── 切换到非 root 运行用户
  └── 执行 java -jar /app/app.jar
```

最终运行镜像可以省去 Maven、Java 源码和编译缓存。将工作目录固定为 `/app`，容器内的目录建议如下。

```text
/app/
├── app.jar
├── config/
│   ├── application.yml
│   └── application-prod.yml
├── src/main/resources/
│   └── chromedriver-linux64/
│       └── chromedriver
└── tmp/
    ├── code_output/
    ├── code_deploy/
    └── screenshots/
```

### 4.3 为什么后端也需要 Node.js

[VueProjectBuilder.java](./src/main/java/com/resky/yuaicodemother/core/builder/VueProjectBuilder.java) 在运行时通过子进程执行以下命令。

```java
String command = String.format("%s install", buildCommand("npm"));
```

```java
String command = String.format("%s run build", buildCommand("npm"));
```

在 Linux 容器中对应以下操作。

```bash
npm install
npm run build
```

下图展示从用户输入到发布的完整流程。

```text
用户输入需求
    ↓
AI 生成 Vue 项目源码
    ↓
后端保存项目文件
    ↓
后端执行 npm install
    ↓
后端执行 npm run build
    ↓
生成 dist 目录
    ↓
用户在线预览、发布
```

如果后端只有 Java，普通接口可能正常，但生成和发布 Vue 项目会失败。还需确保运行用户能够在项目目录和 npm 缓存目录中写入文件、访问依赖仓库，并能安装 Vite 等开发依赖。不要在后端全局设置忽略开发依赖的 npm 选项。

当前代码给安装依赖和构建分别设置了 300 秒、180 秒的超时。排查构建失败时，需同时检查容器网络、写入权限、资源使用和命令退出状态。

### 4.4 浏览器截图

[WebScreenshotUtils.java](./src/main/java/com/resky/yuaicodemother/utils/WebScreenshotUtils.java#L28) 根据运行目录拼接驱动路径。

```java
System.getProperty("user.dir")
    + "/src/main/resources/chromedriver-linux64/chromedriver";
```

当工作目录为 `/app` 时，程序需要访问真实文件 `/app/src/main/resources/chromedriver-linux64/chromedriver`。仅将驱动作为资源打进 JAR 无法满足这个路径要求。

可以通过后端镜像构建步骤兼容当前实现。

1. 安装 Chromium 和与其版本匹配的 ChromeDriver，优先选择同一发行版的软件源。
2. 创建代码要求的驱动目录。
3. 将系统安装的驱动链接到程序查找的位置。下方示例假设驱动位于 `/usr/bin/chromedriver`，构建时以实际安装路径为准。
4. 安装中文字体，确保应用用户可以执行驱动并写入截图目录。
5. 验证后端容器能够通过服务名访问 Nginx 发布目录，检查实际截图和 COS 上传结果。

```text
/app/src/main/resources/chromedriver-linux64/chromedriver
                         ↓
               /usr/bin/chromedriver
```

## 五、前端 Dockerfile 设计

前端使用 Vue 3、Vite 7、TypeScript、Ant Design Vue 和 npm。构建脚本见 [package.json](./yu-ai-code-mother-frontend/package.json)。现有 [.env.production](./yu-ai-code-mother-frontend/.env.production) 已经使用相对路径。

```properties
VITE_DEPLOY_DOMAIN=/dist
VITE_API_BASE_URL=/api
```

推荐使用多阶段构建。

```text
阶段一  Node.js 22
  ├── 复制 package.json 和 package-lock.json
  ├── npm ci
  ├── 复制源码和前端生产环境文件
  └── npm run build
             │
             ▼
           dist/
             │
阶段二  Nginx
  ├── 将 dist 内容复制到 /usr/share/nginx/html/
  ├── 加载站点配置
  └── 启动 Nginx
```

生产环境只需 Nginx 和编译后的静态资源，无需运行 `npm run dev`。构建时保留前端 `.env.production`，其中的 `VITE_*` 值会进入浏览器端资源，不能放入服务端密钥。

## 六、Nginx 配置方案

平台需要处理前端页面、后端接口和用户发布网站三类请求。以 `aicode.example.com` 为例。

| 访问路径 | 处理方式 |
|---|---|
| `https://aicode.example.com/` | 前端 Vue 页面 |
| `/user/login` | Vue Router 页面，直接刷新也应正常 |
| `/api/user/login` | 转发给 Spring Boot |
| `/api/app/{appId}/tasks` | POST 创建后台任务，GET `/{id}/events` 单独订阅 SSE。详见 [升级说明](deploy/generation.md) |
| `/api/static/xxx/` | 后端读取生成源码，提供预览 |
| `/dist/ABC123/` | Nginx 读取用户已发布的网站 |

下面为受控环境的 HTTP 站点示例。正式上线需配置 HTTPS。如果前面还有网关，要同步检查其缓冲、超时和转发请求头设置。

```nginx
server {
    listen 80;
    server_name _;

    root /usr/share/nginx/html;
    index index.html;

    # Vue 前端
    location / {
        try_files $uri $uri/ /index.html;
    }

    # 后端 API
    location /api/ {
        proxy_pass http://backend:8123;

        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Connection "";

        proxy_buffering off;
        proxy_cache off;

        proxy_read_timeout 1200s;
        proxy_send_timeout 1200s;
    }

    # 用户发布的网站
    location /dist/ {
        alias /data/code_deploy/;
        index index.html;
    }
}
```

### 6.1 SSE 流式响应

[AppChatPage.vue](./yu-ai-code-mother-frontend/src/pages/app/AppChatPage.vue) 使用 `EventSource` 请求 [AppController.java](./src/main/java/com/resky/yuaicodemother/controller/AppController.java) 中的生成接口。后端通过 `Flux` 持续输出内容。

代理缓冲或超时设置不合适时，用户可能长时间看不到内容、一次收到大量文本或中途断开。重点检查以下设置。

```nginx
proxy_buffering off;
proxy_cache off;
proxy_read_timeout 1200s;
```

`proxy_read_timeout` 控制两次读取上游响应之间允许的空闲时间。Spring Boot 已使用 `/api` 上下文，示例中的 `proxy_pass http://backend:8123;` 保留原始路径。在该 `location` 中给地址末尾额外加上 `/` 会改变转发路径。详见 [Nginx 官方代理文档](https://nginx.org/en/docs/http/ngx_http_proxy_module.html)。

### 6.2 平台部署与用户网站发布

```text
aicode.example.com/
    └── AI 代码生成平台

aicode.example.com/dist/ABC123/
    └── 用户 A 生成的网站

aicode.example.com/dist/DEF456/
    └── 用户 B 生成的网站
```

预览和发布使用不同的目录与读取方式。

- [StaticResourceController.java](./src/main/java/com/resky/yuaicodemother/controller/StaticResourceController.java) 从 `code_output` 提供预览。Vue 工程的预览入口通常为 `/api/static/vue_project_{appId}/dist/index.html`。
- [AppServiceImpl.java](./src/main/java/com/resky/yuaicodemother/service/impl/AppServiceImpl.java#L243) 在发布 Vue 工程时执行构建，将 `dist` 内容复制到 `code_deploy/{deployKey}/`，创建访问链接并异步生成封面。普通 HTML 和多文件项目直接复制源目录内容。
- Nginx 通过只读挂载访问发布目录。验收时应打开发布页并检查 JS、CSS、图片等资源是否能从子路径加载。

同域 `/dist/` 方案便于兼容当前前端。对不可信用户开放时，应将生成内容与平台登录页面隔离到不同的源，见第十二节。

## 七、数据持久化方案

[AppConstant.java](./src/main/java/com/resky/yuaicodemother/constant/AppConstant.java#L18) 定义了两个重要目录。

```java
String CODE_OUTPUT_ROOT_DIR =
    System.getProperty("user.dir") + "/tmp/code_output";

String CODE_DEPLOY_ROOT_DIR =
    System.getProperty("user.dir") + "/tmp/code_deploy";
```

`code_output` 保存生成的项目源码，后续编辑、预览和下载依赖其中的文件。`code_deploy` 保存已发布的网站。若只把文件写进容器可写层，删除并重建容器可能导致文件丢失。

### 7.1 可选的宿主机目录方案（当前默认使用命名卷）

```text
/opt/yu-ai-code-mother/
├── compose.yaml
├── .env
├── config/
│   ├── application.yml
│   ├── application-prod.yml
│   └── nginx.conf
├── data/
│   ├── mysql/
│   ├── redis/
│   ├── code_output/
│   └── code_deploy/
└── logs/
    ├── backend/
    └── nginx/
```

这里展示的是部署相关目录。若在服务器上构建镜像，同级还需保留第三节中的构建文件、源码和 SQL。若由 CI 构建镜像，服务器可以直接拉取已发布的镜像。

### 7.2 使用宿主机目录时的挂载关系

| 宿主机目录或文件 | 容器内位置 | 权限 |
|---|---|---|
| `data/mysql` | MySQL 的 `/var/lib/mysql` | 读写 |
| `data/redis` | Redis 的 `/data` | 读写 |
| `data/code_output` | 后端的 `/app/tmp/code_output` | 读写 |
| `data/code_deploy` | 后端的 `/app/tmp/code_deploy` | 读写 |
| `data/code_deploy` | Nginx 的 `/data/code_deploy` | 只读 |
| `config/application.yml` | 后端的 `/app/config/application.yml` | 只读 |
| `config/application-prod.yml` | 后端的 `/app/config/application-prod.yml` | 只读 |
| `config/nginx.conf` | Nginx 的 `/etc/nginx/conf.d/default.conf` | 只读 |

```text
       Spring Boot 容器
               │ 写入
               ▼
    宿主机 data/code_deploy
               │ 只读挂载
               ▼
          Nginx 容器
               │
               ▼
        用户访问发布网站
```

部署前创建宿主机目录，并按容器运行用户设置权限。如果已有项目数据，先备份数据库和两个代码目录，再将原 `tmp/code_output`、`tmp/code_deploy` 中需要保留的内容迁移到新位置。只迁移数据库会留下应用记录，却无法打开对应的源码或网站。

截图目录可按临时文件管理。日志可先通过 `docker compose logs` 查看。若改用文件日志，再配置挂载与轮转。持久化目录仍需独立备份。

## 八、生产环境配置管理

### 8.1 复用外部生产配置的可选方案

项目当前存在以下配置文件。

```text
application.yml
application-local.yml
application-prod.yml
application-prod-backup.yml
```

默认激活的环境是 `local`。部署时可在 Compose 后端服务上设置以下环境变量。

```yaml
environment:
  SPRING_PROFILES_ACTIVE: prod
```

当数据库和 Redis 都部署在同一个 Compose 网络中时，可以用环境变量覆盖连接信息。以下片段中的变量由服务器提供。

```yaml
environment:
  SPRING_PROFILES_ACTIVE: prod
  SPRING_DATASOURCE_URL: jdbc:mysql://mysql:3306/yu_ai_code_mother
  SPRING_DATASOURCE_USERNAME: ${MYSQL_USER}
  SPRING_DATASOURCE_PASSWORD: ${MYSQL_PASSWORD}
  SPRING_DATA_REDIS_HOST: redis
  SPRING_DATA_REDIS_PORT: 6379
  SPRING_DATA_REDIS_PASSWORD: ${REDIS_PASSWORD}
```

服务间连接关系如下。

```text
backend  → mysql:3306
backend  → redis:6379
frontend → backend:8123
```

容器内的 `localhost` 指向当前容器自身。使用已有数据库时，应替换成后端容器能够访问的实际地址，并保留适用于该数据库的连接参数。

可以将基础配置与生产配置以只读文件挂载至 `/app/config/`。工作目录为 `/app` 时，Spring Boot 可以从该位置读取外部配置。需要指定其他位置时可以使用 `SPRING_CONFIG_ADDITIONAL_LOCATION`。加载顺序参见 [Spring Boot 3.5 外部化配置文档](https://docs.spring.io/spring-boot/3.5/reference/features/external-config.html)。

### 8.2 发布地址和外部依赖

后端根据 `code.deploy-host` 拼接用户访问的应用地址。假设域名为 `aicode.example.com`，建议使用以下完整地址，末尾不带斜杠。

```text
https://aicode.example.com/dist
```

浏览器收到的链接示例为 `https://aicode.example.com/dist/ABC123/`。Docker 环境单独配置 `code.screenshot-host=http://frontend/dist`，让后端容器中的 Chrome 访问 `http://frontend/dist/ABC123/`。没有单独设置截图地址时沿用 `code.deploy-host`。

部署时还应检查模型服务、腾讯云 COS、DashScope、Pexels 和 npm 仓库的网络连通性及授权。生产环境建议检查模型请求、响应日志是否会记录用户输入或生成内容。

### 8.3 密钥和构建上下文

**首次检查发现 `src/main/resources/application-prod-backup.yml` 已加入 Git 暂存区，其中多项凭据字段与生产配置相同。** 提交代码或构建镜像前，应先核实该文件是否包含真实密钥，避免将其推送到代码仓库或镜像仓库。若真实密钥已泄露，应进行轮换。本文不记录任何凭据值。

建议在后端构建上下文中排除以下内容。示例按第七节的外部挂载方案编写，基础配置也由服务器提供。

```text
.git
.idea
target
tmp
data
logs
config
.env
**/node_modules
**/dist
yu-ai-code-mother-frontend
src/main/resources/application.yml
src/main/resources/application-local.yml
src/main/resources/application-prod.yml
src/main/resources/application-prod-backup.yml
```

- 前端使用自己的 `.dockerignore`，排除本地缓存、`node_modules`、`dist` 和私有环境文件，保留构建所需的 `.env.production`。
- `.gitignore` 和 `.dockerignore` 是独立的规则。排除源码中的敏感文件后，应检查最终 JAR 和镜像，避免复用包含敏感配置的旧构建产物。
- 服务器上的真实配置文件和 `.env` 应限制读取权限。不要通过前端变量、构建参数、镜像层或公开日志传递服务端密钥。

详见 [Docker 构建上下文文档](https://docs.docker.com/build/concepts/context/)。

## 九、MySQL 和 Redis 部署方案

### 9.1 MySQL

使用新建的 MySQL 实例和空数据目录时，可以将 [create_sql.sql](./sql/create_sql.sql) 挂载到官方镜像的初始化目录。

```yaml
volumes:
  - ./data/mysql:/var/lib/mysql
  - ./sql/create_sql.sql:/docker-entrypoint-initdb.d/01-init.sql:ro
```

现有建表脚本创建 `yu_ai_code_mother` 数据库，包含以下表和字段。

| 对象 | 用途 |
|---|---|
| `user` | 用户信息 |
| `app` | 应用信息，已包含 `generationStatus` 字段 |
| `chat_history` | 对话历史 |
| `ai_model_usage` | AI 模型调用用量 |

**新库使用当前建表脚本即可。** [20260702_ai_cost_control.sql](./sql/migration/20260702_ai_cost_control.sql) 会再次为 `app` 添加 `generationStatus`，重复执行可能导致列已存在的错误。

如果使用已有生产数据库，先备份并核对表结构、字段和历史迁移记录，再判断是否需要迁移。不要对已有数据目录重复初始化。为后端准备仅具备业务所需权限的数据库账号。

### 9.2 Redis

当前 Redis 承担 Spring Session 登录状态、对话记忆、Redisson 限流、AI 调用额度控制和部分缓存。建议启用密码认证、AOF 持久化、数据卷、内部网络访问和健康检查。

[RedissonConfig.java](./src/main/java/com/resky/yuaicodemother/ratelimiter/config/RedissonConfig.java) 设置了密码和数据库编号，没有设置自定义 Redis 用户名。[RedisChatMemoryStoreConfig.java](./src/main/java/com/resky/yuaicodemother/config/RedisChatMemoryStoreConfig.java) 会根据配置设置用户名和密码。为兼容现有实现，优先使用默认用户认证，并分别验证 Session、对话记忆和限流功能。

## 十、Docker Compose 编排设计

下方为服务职责示意，省略了具体镜像、构建参数、密码、端口、健康检查和卷定义，不能直接作为完整的 `compose.yaml` 启动。

```yaml
services:
  mysql:
    # MySQL 官方镜像
    # 数据持久化、首次初始化、健康检查

  redis:
    # Redis 官方镜像
    # 密码认证、AOF 持久化、健康检查

  backend:
    # 构建后端 Dockerfile，激活 prod
    # 挂载外部配置、生成代码和发布目录
    # 等待 MySQL、Redis 健康

  frontend:
    # 构建前端 Dockerfile，Nginx 对外提供服务
    # 只读挂载发布目录和站点配置
    # 反向代理后端

networks:
  app-network:
    driver: bridge
```

建议启动顺序如下。

```text
MySQL ────┐
          ├──→ Backend ───→ Frontend
Redis ────┘
```

具体实现时应为 MySQL 和 Redis 定义健康检查，再让后端通过 `depends_on` 和 `condition: service_healthy` 等待依赖就绪。服务可按需要选用 `restart: unless-stopped`。若定义了 `app-network`，记得将服务加入该网络，或统一采用 Compose 默认网络。

后端已有 [HealthController.java](./src/main/java/com/resky/yuaicodemother/controller/HealthController.java) 提供以下接口，注意路径末尾的斜杠。

```http
GET /api/health/
```

该接口返回包含 `ok` 的业务响应，可验证 HTTP 服务是否启动。MySQL、Redis、AI 模型和 COS 的实际可用性仍需单独验证。若容器健康检查依赖 `curl` 或 `wget`，镜像中需要包含对应工具。

## 十一、服务器配置建议

下表仅用于初步选型，尚未针对本项目压测。Vue 构建和无头浏览器截图会与 Java 服务争用 CPU 和内存。

| 服务器配置 | 适用情况 |
|---|---|
| 2 核 2 GB | 资源紧张，不推荐同时运行完整服务 |
| 2 核 4 GB | 个人演示、低并发测试 |
| **4 核 8 GB** | 推荐作为完整单机部署的起点 |
| 8 核 16 GB | 多用户使用、较多并发构建，仍需实测 |

建议初期预留至少 50 GB 磁盘空间。每个生成的 Vue 项目都可能包含独立的 `node_modules`，应持续观察 `code_output`、发布目录、数据库、日志和镜像缓存的增长。根据实际构建峰值、并发量和保留周期调整容量。

## 十二、动态代码构建和网站隔离

后端会在 AI 生成的工程中执行以下命令。

```bash
npm install
npm run build
```

依赖安装和构建过程可能运行项目或依赖包定义的脚本，机制见 [npm 官方脚本文档](https://docs.npmjs.com/cli/v10/using-npm/scripts/)。这些脚本若与 Spring Boot 共用运行用户和容器，就可能接触后端可访问的生产配置、文件和网络资源。只读挂载能防止改写文件，无法防止读取凭据。

### 12.1 第一阶段，个人演示和受控使用

先保留现有业务调用方式。

```text
Backend 容器
├── Spring Boot
├── Node.js
├── npm
└── Chromium
```

建议落实以下措施。

- 使用非 root 用户运行后端，限制容器 CPU、内存和并发构建数。
- 不挂载 Docker Socket，不使用特权容器，仅挂载必要目录。
- 限制平台访问用户范围，避免接受不可信来源的任意构建请求。
- 检查生成代码、依赖来源和启动参数。现有截图代码使用 `--no-sandbox`，需要将浏览器处理不可信网页的风险纳入评估。
- 对宿主机目录设置最小权限，避免向 Nginx 暴露生成源码、配置文件和密钥。

### 12.2 第二阶段，面向公网用户

建议在开放不可信用户注册和构建前，将构建与截图从后端拆出。

```text
                 Spring Boot
                      │
              ┌───────┴───────┐
              ▼               ▼
        独立构建容器       独立截图容器
          Node.js           Chromium
              │               │
              └───────┬───────┘
                      ▼
                  生成产物
```

为每次构建分配隔离的工作目录和资源额度，限制网络访问与执行时间，不向构建任务提供数据库密码、模型密钥或 COS 密钥。截图任务同样需要限制可访问的目标和资源。

发布页和预览页会执行用户生成的脚本。即使路径不同，`/dist/`、`/api/static/` 和平台页面仍可能处于同一源。公网版本应将生成内容与平台登录页面隔离到独立源，并审查 Cookie 范围、跨域授权和预览嵌入策略。此阶段涉及业务代码和架构调整。

## 十三、实际部署流程与功能验收

以下步骤使用项目根目录的 Dockerfile 和 Compose 文件。首次部署前按[运行说明](./deploy/README.md)准备 `deploy/.env`。

### 13.1 准备 Docker 环境

安装 Docker Engine 和 Docker Compose 插件，确认可以执行以下命令。

```bash
docker --version
docker compose version
```

### 13.2 准备项目、配置和数据

将项目放到 `/opt/yu-ai-code-mother`，创建持久化目录，准备外部配置、数据库账号、Redis 密码、AI 服务和 COS 凭据，核实发布域名及证书。如果使用已有数据库和代码目录，先完成备份与迁移。

```bash
cd /opt/yu-ai-code-mother
docker compose --env-file deploy/.env config --quiet
```

先确认编排文件可解析、变量齐全，再开始构建。避免在公开日志中输出展开后的完整配置。

### 13.3 构建镜像

```bash
docker compose --env-file deploy/.env build
```

检查前端类型检查与打包是否成功，后端是否生成可启动 JAR，镜像中是否具备正确版本的 Node.js、npm、Chromium 和 ChromeDriver。

### 13.4 启动服务

```bash
docker compose --env-file deploy/.env up -d
```

也可以合并构建和启动两步。

```bash
docker compose --env-file deploy/.env up -d --build
```

### 13.5 检查运行状态

```bash
docker compose --env-file deploy/.env ps
docker compose --env-file deploy/.env logs --tail=100 backend
docker compose --env-file deploy/.env logs --tail=100 frontend
```

需要持续跟踪某项服务时，分别执行以下命令，按 Ctrl+C 退出跟踪。

```bash
docker compose --env-file deploy/.env logs -f backend
docker compose --env-file deploy/.env logs -f frontend
```

按默认端口启动后，可通过入口检查转发结果。

```bash
curl -fsS http://127.0.0.1:8080/api/health/
```

如已配置 HTTPS 或由其他端口提供服务，应改用实际入口。查看后端启动日志，确认激活的是 `prod`，并核对数据库、Redis 和模型连接状态。

### 13.6 功能验收

建议用一个测试账号分别创建 HTML 和 Vue 项目，记录应用 ID、发布链接和文件位置，用于重建前后对照。

| 完成 | 验收项 | 通过标准 |
|---|---|---|
| ☐ | 健康检查 | `/api/health/` 返回成功响应，数据包含 `ok` |
| ☐ | 前端路由 | 直接刷新登录页、对话页仍能加载 |
| ☐ | 用户登录 | 登录后刷新页面仍能获取用户信息，Redis Session 正常 |
| ☐ | AI 对话 | SSE 逐步输出，长时间生成不会被代理提前切断 |
| ☐ | HTML 生成 | 页面可预览，样式和脚本加载正常 |
| ☐ | Vue 项目生成 | 后端 npm 安装和构建成功，能打开预览页面 |
| ☐ | 二次编辑 | 再次进入应用可读取历史和源码，编辑后预览更新 |
| ☐ | 代码下载 | ZIP 可正常下载和解压 |
| ☐ | 应用发布 | `/dist/{deployKey}/` 可访问，JS、CSS 和图片路径正确 |
| ☐ | 封面截图 | Selenium 可打开发布地址，中文显示正常 |
| ☐ | COS 上传 | 上传成功，封面可正常访问 |
| ☐ | 容器重建 | 在测试环境重建后，原用户、代码和发布网站仍可用 |

## 十四、实施优先级与后续优化

建议先完成单机 Docker Compose 部署。现阶段无需引入 Kubernetes。

| 实施阶段 | 工作内容 | 优先级 |
|---|---|---|
| 第一阶段 | 后端 Dockerfile、多阶段构建 | P0 |
| 第一阶段 | Node.js、Chromium 与 ChromeDriver 运行环境 | P0 |
| 第一阶段 | 前端 Dockerfile、Nginx 和 SSE 代理 | P0 |
| 第一阶段 | Compose 编排、服务健康检查 | P0 |
| 第一阶段 | 数据持久化、备份和密钥隔离 | P0 |
| 第二阶段 | 域名、HTTPS、日志管理 | P1，公网访问前完成 HTTPS |
| 第二阶段 | GitHub Actions 自动构建与部署 | P1 |
| 第三阶段 | 构建沙箱、独立截图服务、生成内容域名隔离 | 面向不可信用户开放前完成 |

第一阶段的主要交付物为 **两份 Dockerfile、一份 Compose 编排文件、一份 Nginx 站点配置**，以及配套的构建排除规则、数据挂载和外部配置管理。可优先通过容器工作目录、驱动软链接、外部配置和共享目录适配现有 Java 与 Vue 业务逻辑。

若用于 Java 后端或 AI 应用工程项目展示，建议在实际完成部署后保留镜像构建结果、容器健康状态、流式输出、Vue 构建及重建后数据仍可访问的验证记录。多阶段构建、容器编排、SSE 代理、共享数据卷和动态代码隔离均可作为技术讨论主题。尚未完成的隔离和自动化方案应明确标注为后续设计。
