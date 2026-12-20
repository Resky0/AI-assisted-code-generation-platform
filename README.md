# AI-assisted-code-generation-platform

> **升级前请阅读[生成任务升级说明](deploy/generation.md)。** 需要迁移任务表，前端和后端需一起更新。

用自然语言生成 HTML 页面、多文件网站或 Vue 3 工程。你可以在对话中修改页面，在线预览，下载源码 ZIP，或发布为可分享的网页。发布后，后台会自动截图并将封面上传至腾讯云 COS。

[Docker 快速启动](#快速启动) · [本地开发](#本地开发) · [分支与持续集成](#分支与持续集成) · [部署配置](deploy/README.md) · [贡献指南](CONTRIBUTING.md)

## 快速启动

准备 Git、支持 Linux 容器的 Docker、Docker Compose v2 和可用的模型 API 密钥。仓库的 [compose.yaml](compose.yaml) 会构建前后端镜像，并启动独立的 MySQL 和 Redis。首次启动使用新数据卷。

### 1. 获取稳定版本

```bash
git clone --branch main https://github.com/Resky0/AI-assisted-code-generation-platform.git
cd AI-assisted-code-generation-platform
```

### 2. 配置运行环境

将 [deploy/.env.example](deploy/.env.example) 复制为 `deploy/.env`。已有配置时请保留原文件。按所用终端选择一条命令。

```powershell
# Windows PowerShell
if (-not (Test-Path -LiteralPath deploy/.env)) { Copy-Item -LiteralPath deploy/.env.example -Destination deploy/.env }
```

```bash
# Linux / macOS
test -f deploy/.env || (umask 077 && cp deploy/.env.example deploy/.env)
```

| 配置项 | 用途 |
| --- | --- |
| `MYSQL_ROOT_PASSWORD`、`MYSQL_PASSWORD`、`REDIS_PASSWORD` | 分别设置三个独立的随机密码。 |
| `AI_API_KEY`、`AI_BASE_URL`、`AI_MODEL`、`AI_REASONING_MODEL` | 使用百炼北京兼容接口，配置 [免费白名单](deploy/free-models.md)。仅设置模型名称不会授权调用。 |
| `PUBLIC_ORIGIN` | 填写浏览器实际访问的站点地址，包含协议和必要端口，末尾不加斜杠。通过域名发布时应与反向代理的站点域名一致。 |
| `COS_*` | 需要自动封面时配置存储桶、地域、访问域名和上传凭据。 |

### 3. 启动并验证

```bash
docker compose --env-file deploy/.env config --quiet
docker compose --env-file deploy/.env up -d --build --wait
docker compose --env-file deploy/.env ps
```

默认打开 [平台首页](http://127.0.0.1:8080/) 和 [健康接口](http://127.0.0.1:8080/api/health/)。注册登录后，可以尝试输入“用 Vue 3 创建一个支持添加、完成和筛选任务的看板”。生成会消耗模型额度。

1. 等待页面完成构建，在预览窗口添加任务并切换筛选条件。
2. 下载 ZIP，确认包含 Vue 源码和 `package.json`。
3. 点击部署，在新窗口打开返回的链接，检查样式与交互。配置 COS 后，稍等片刻再查看应用封面。

如已有外部 MySQL、Redis 或站点网关，请先核对网络、数据卷和反向代理配置。详见 [Docker 运行与配置说明](deploy/README.md)。

## 分支与持续集成

`main` 保存稳定发布版本，`dev` 用于集成测试。开发前先同步 `dev`，每项需求创建独立分支。旧的 `master` 保留历史。

```text
feat/*、fix/*、chore/*、ci/*
        ↓ PR · 自动构建和测试
       dev
        ↓ 集成验证通过后，从 dev 提交发布 PR
       main
```

| 触发条件 | [GitHub Actions 工作流](.github/workflows/ci.yml) 的行为 |
| --- | --- |
| 向 `dev` 提交 PR | 检查任务分支名称，运行测试和构建。 |
| 推送或合并到 `dev` | 对集成后的版本重新执行测试和构建。 |
| 向 `main` 提交 PR | 检查来源是否为本仓库的 `dev`，验证待发布版本。 |

CI 并行执行 Java 21 的隔离单元测试及 JAR 打包、Node.js 22 的 TypeScript 类型检查及 Vite 构建。两项通过后，分别验证前后端 Docker 镜像构建。镜像仅保留在临时运行环境，合并到 `main` 不会部署到生产服务器。

提交和 PR 标题采用 Conventional Commits，例如 `fix(app): 等待 Vue 构建完成后再显示预览`。分支命名、合并方式和发布步骤见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 项目演示

### 首页与应用广场

![image-20260527202037798](https://raw.githubusercontent.com/Resky0/MdPicture/img/img/image-20260527202037798.png)

### AI 对话生成页面

![image-20260527202135703](https://raw.githubusercontent.com/Resky0/MdPicture/img/img/image-20260527202135703.png)

### 应用部署效果

![image-20260527202207628](https://raw.githubusercontent.com/Resky0/MdPicture/img/img/image-20260527202207628.png)

### 后台管理

![image-20260527202410331](https://raw.githubusercontent.com/Resky0/MdPicture/img/img/image-20260527202410331.png)

## 核心功能

- **创建与生成**　首次发起生成请求时检查配额并选择生成类型，通过 SSE 流式返回代码。
- **预览与修改**　保留应用级对话历史，支持在预览区选择元素，将元素信息带入下一轮修改。
- **下载与发布**　创建者可下载源码、发布应用并分享链接。后台使用 Selenium 和 Chromium 截图，上传 COS 后更新封面。
- **用户与管理**　支持注册登录、精选应用、用户管理、对话记录和 AI 用量查询。使用 Redis 和 Redisson 实现缓存、限流与配额控制。

## 技术栈

### 后端

- Java 21
- Spring Boot 3.5.10
- Spring Web / AOP / Session
- MyBatis-Flex
- MySQL
- Redis / Redisson / Spring Session Data Redis
- LangChain4j
- LangGraph4j
- Reactor Flux + Server-Sent Events
- Knife4j / OpenAPI 3
- Selenium / WebDriverManager
- 腾讯云 COS
- DashScope / OpenAI Compatible API
- Hutool

### 前端

- Vue 3
- TypeScript
- Vite
- Vue Router
- Pinia
- Ant Design Vue
- Axios
- Markdown-it
- Highlight.js

## 系统架构

```mermaid
flowchart LR
    User["用户"] --> Frontend["Vue 前端"]
    Frontend --> Backend["Spring Boot API"]
    Backend --> Auth["用户与权限模块"]
    Backend --> App["应用管理模块"]
    Backend --> AI["AI 代码生成模块"]
    Backend --> History["对话历史模块"]
    Backend --> Static["静态预览 / 部署模块"]
    Backend --> DB[("MySQL")]
    Backend --> Redis[("Redis")]
    AI --> LLM["大模型服务"]
    AI --> Tools["文件工具 / 图片工具 / 项目构建"]
    Static --> COS["对象存储"]
```

## 生成流程

```mermaid
sequenceDiagram
    participant U as 用户
    participant F as 前端
    participant B as 后端
    participant A as AI 服务
    participant S as 文件系统

    U->>F: 输入应用需求
    F->>B: 创建应用
    B-->>F: 返回应用 ID
    F->>B: 建立 SSE 生成连接
    B->>B: 校验权限及额度
    opt 首次生成
        B->>A: 判断生成类型
    end
    B->>A: 流式生成代码
    A-->>B: 返回生成片段
    B-->>F: 推送生成内容
    B->>S: 保存生成文件
    opt Vue 工程
        B->>S: 异步安装依赖并构建 dist
    end
    F->>B: 请求静态预览
    B-->>F: 返回生成页面资源
    F->>B: 发布应用
    B->>S: 发布 Vue 构建产物或静态文件
    B-->>F: 返回发布链接
    B->>B: 异步截图并更新封面
```

## 项目结构

```text
.
├── .github/workflows/ci.yml         # GitHub Actions 检查
├── CONTRIBUTING.md                   # 分支与提交规范
├── Dockerfile                        # 后端镜像
├── compose.yaml                      # 本地四服务编排
├── deploy/                           # 环境模板、Spring 和 Nginx 配置
├── sql/                              # 数据库初始化脚本
│   └── create_sql.sql
├── src/
│   ├── main/
│   │   ├── java/com/resky/yuaicodemother/
│   │   │   ├── ai/                  # LangChain4j AI 服务、模型与工具调用
│   │   │   ├── annotation/          # 权限注解
│   │   │   ├── aop/                 # 权限拦截
│   │   │   ├── common/              # 通用响应、分页、删除请求
│   │   │   ├── config/              # CORS、Redis、AI 模型、COS 等配置
│   │   │   ├── constant/            # 常量
│   │   │   ├── controller/          # REST API 控制器
│   │   │   ├── core/                # 代码解析、保存、构建、流处理
│   │   │   ├── exception/           # 全局异常处理
│   │   │   ├── langgraph4j/         # 工作流、节点、图片资源收集工具
│   │   │   ├── manager/             # COS 管理
│   │   │   ├── mapper/              # MyBatis-Flex Mapper
│   │   │   ├── model/               # DTO、Entity、Enum、VO
│   │   │   ├── ratelimiter/         # 接口限流
│   │   │   ├── service/             # 业务服务
│   │   │   └── utils/               # 工具类
│   │   └── resources/
│   │       ├── mapper/              # XML Mapper
│   │       ├── prompt/              # AI 系统提示词
│   │       ├── application.yml
│   │       └── application-local.yml  # 本地创建，Git 忽略
│   └── test/                        # 后端测试
├── tmp/                             # 生成代码与部署产物目录
├── yu-ai-code-mother-frontend/       # Vue 前端项目
│   ├── src/
│   │   ├── api/                     # OpenAPI 生成的接口请求
│   │   ├── components/              # 公共组件
│   │   ├── config/                  # 前端环境配置
│   │   ├── layouts/                 # 页面布局
│   │   ├── pages/                   # 页面
│   │   ├── router/                  # 路由
│   │   ├── stores/                  # Pinia 状态
│   │   └── utils/                   # 工具函数
│   ├── Dockerfile                    # 前端镜像
│   ├── package.json
│   └── vite.config.ts
├── pom.xml
└── README.md
```

## 本地开发

直接运行源码时，准备 JDK 21、Maven 3.9 或 Maven Wrapper、Node.js 22、MySQL 8 和 Redis。后端构建用户生成的 Vue 项目也会调用 npm。使用截图功能还需配置 Chromium、匹配的驱动和腾讯云 COS。

### 1. 从 dev 创建任务分支

在已克隆的仓库内执行以下命令。先确认工作区干净，遇到分支分叉时先检查差异。

```bash
git status --short --branch
git fetch origin
git switch dev
git merge --ff-only origin/dev
git switch -c feat/task-filter
```

### 2. 初始化数据库

在独立的开发数据库环境中执行初始化脚本。

```bash
mysql -u root -p < sql/create_sql.sql
```

脚本会创建 `yu_ai_code_mother` 数据库，并初始化以下四张表。

- `user` 用户表
- `app` 应用表
- `chat_history` 对话历史表
- `ai_model_usage` 模型调用与用量记录表
- `generation_task` 后台任务、幂等键、进度快照和终态记录表

### 3. 配置后端

后端默认读取 `src/main/resources/application.yml`，并启用 `local` profile。请根据本地环境配置数据库、Redis、AI 模型和对象存储。

在 `src/main/resources/application-local.yml` 覆盖本地配置。下面的值仅作示例，按实际服务替换。该文件已被 Git 忽略。

```yaml
spring:
  datasource:
    url: jdbc:mysql://localhost:3306/yu_ai_code_mother
    username: root
    password: your-password
  data:
    redis:
      host: localhost
      port: 6379
      database: 1

server:
  port: 8123
  servlet:
    context-path: /api

langchain4j:
  open-ai:
    chat-model:
      base-url: https://your-model-compatible-endpoint
      api-key: your-api-key
      model-name: your-model-name
    streaming-chat-model:
      base-url: https://your-model-compatible-endpoint
      api-key: your-api-key
      model-name: your-streaming-model-name
    routing-chat-model:
      base-url: https://your-model-compatible-endpoint
      api-key: your-api-key
      model-name: your-routing-model-name
    reasoning-streaming-chat-model:
      base-url: https://your-model-compatible-endpoint
      api-key: your-api-key
      model-name: your-reasoning-model-name

cos:
  client:
    host: your-cos-domain
    secretId: your-secret-id
    secretKey: your-secret-key
    region: ap-shanghai
    bucket: your-bucket-name

pexels:
  api-key: your-pexels-api-key

dashscope:
  api-key: your-dashscope-api-key
  image-model: your-image-model-name
```

### 4. 启动后端

```bash
./mvnw spring-boot:run
```

Windows 环境可使用

```powershell
.\mvnw.cmd spring-boot:run
```

后端默认地址

```text
http://localhost:8123/api
```

接口文档默认地址

```text
http://localhost:8123/api/doc.html
```

健康检查

```text
GET http://localhost:8123/api/health/
```

### 5. 配置前端

进入前端目录

```bash
cd yu-ai-code-mother-frontend
npm ci
```

本地开发环境变量位于 `.env.development` 

```env
VITE_DEPLOY_DOMAIN=http://localhost
VITE_API_BASE_URL=/api
```

Vite 将 `/api` 请求代理到以下后端地址。

```text
http://localhost:8123
```

### 6. 启动前端

```bash
npm run dev
```

前端启动后访问终端输出的本地地址，通常为 `http://localhost:5173`。


## 常用命令

### 后端

在项目根目录执行下列命令。CI 提供一次性 Redis，本机需将 `P0_TEST_REDIS_PORT` 设为本机一次性空 Redis 的映射端口，否则只跳过预算并发测试。切勿指向业务实例。完整测试套件中部分用例依赖数据库、Redis 或外部模型，运行前先确认测试环境与费用。

```bash
mvn -B -ntp -DfailIfNoTests=true -Dtest=AiCostControlServiceImplTest,AppCoverAddressTest,AppServiceRoutingDeferralTest,ChatHistoryServiceImplTest,StreamHandlerLongMessageTest,TokenStreamLimitPolicyTest,FlashGenerationTest,FreeModelClientTest,GenerationTasksTest,RedisBudgetTest clean package
```

### 前端

```bash
# 安装依赖
npm ci

# 开发环境
npm run dev

# 类型检查 + 构建
npm run build

# 预览构建产物
npm run preview

# 代码检查
npm run lint

# 格式化
npm run format

# 根据后端 OpenAPI 重新生成接口
npm run openapi2ts
```

## 主要页面

- `/` 首页，创建应用、查看我的应用、查看精选应用。
- `/user/login` 用户登录。
- `/user/register` 用户注册。
- `/app/chat/:id` 应用对话生成页，包含 AI 对话、实时预览、部署、下载和可视化编辑辅助。
- `/app/edit/:id` 应用编辑页。
- `/admin/userManage` 用户管理。
- `/admin/appManage` 应用管理。
- `/admin/aiUsage` 管理员查看 AI 用量。
- `/admin/chatManage` 对话记录管理。

## 主要接口

后端统一前缀为 `/api`。

### 用户接口

- `POST /user/register` 用户注册
- `POST /user/login` 用户登录
- `GET /user/get/login` 获取当前登录用户
- `POST /user/logout` 退出登录
- `POST /user/list/page/vo` 管理员分页查询用户

### 应用接口

- `POST /app/add` 创建应用
- `POST /app/{appId}/tasks` 创建任务，正文提供 `requestKey` 和 `message`
- `GET /app/{appId}/tasks/latest` 恢复当前阶段与快照
- `GET /app/{appId}/tasks/{id}/events?after=0` 订阅增量，支持 `Last-Event-ID`
- `POST /app/{appId}/tasks/{id}/stop` 主动停止任务
- `POST /app/deploy` 部署应用
- `GET /app/download/{appId}` 下载应用代码
- `POST /app/delete` 删除应用
- `POST /app/update` 更新应用
- `GET /app/get/vo` 获取应用详情
- `POST /app/my/list/page/vo` 分页查询我的应用
- `POST /app/good/list/page/vo` 分页查询精选应用
- `POST /app/admin/list/page/vo` 管理员分页查询应用
- `POST /app/admin/update` 管理员更新应用
- `POST /app/admin/delete` 管理员删除应用

### 对话历史接口

- `GET /chatHistory/app/{appId}` 游标分页查询应用对话历史
- `POST /chatHistory/admin/list/page/vo` 管理员分页查询全部对话历史

### AI 配额与用量

- `GET /ai/cost/quota` 查询当前用户的可用配额。
- `GET /ai/cost/admin/summary` 获取管理员用量概览。
- `POST /ai/cost/admin/records/page` 分页查询调用记录。

### 静态资源与健康检查

- `GET /static/{dir}/**` 访问生成后的静态资源
- `GET /health/` 健康检查

## 代码生成类型

| 类型 | 值 | 说明 |
| --- | --- | --- |
| 原生 HTML | `html` | 生成单文件 HTML 应用 |
| 原生多文件 | `multi_file` | 生成 HTML、CSS、JS 等多文件结构 |
| Vue 工程 | `vue_project` | 生成 Vue 项目，部署前会执行项目构建 |

生成代码默认保存到

```text
tmp/code_output
```

部署产物默认保存到

```text
tmp/code_deploy
```

## 权限说明

- 普通用户可创建、编辑、删除、部署、下载自己的应用。
- 普通用户可查看精选应用和应用详情。
- 管理员可管理用户、应用和对话历史。
- 管理员可设置应用优先级，优先级为 `99` 的应用会进入精选列表。

## 常见问题

| 现象 | 优先检查 |
| --- | --- |
| Vue 生成结束后暂时无法预览 | [#1](https://github.com/Resky0/AI-assisted-code-generation-platform/issues/1) 记录了生成状态先于构建完成的问题。查看后端 npm 日志，确认 `dist/index.html` 已生成。 |
| 生成中断，提示稍后重试 | 先检查平台配额，再检查模型供应商额度及模型权限。供应商额度不足也可能返回通用错误，见 [#2](https://github.com/Resky0/AI-assisted-code-generation-platform/issues/2)。 |
| 发布链接返回 404 | 核对 `PUBLIC_ORIGIN` 是否匹配浏览器访问的域名，并检查 Nginx 的 `/dist/` 路由和共享发布目录。 |
| 页面能打开，登录出现 502 | 检查反向代理是否指向实际映射的前端端口。仓库 Compose 默认入口为 `127.0.0.1:8080`，前端通过容器网络访问 `backend:8123`。 |
| 发布成功但没有封面 | 截图异步执行。确认截图进程能访问发布页，再检查浏览器驱动、COS 上传权限和图片访问地址。 |

## License

当前仓库未声明明确许可证。如需开源发布，建议补充 `LICENSE` 文件。
