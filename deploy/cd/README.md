# 镜像交付 MVP · [#31](https://github.com/Resky0/AI-assisted-code-generation-platform/issues/31)

范围为 T001～T020。任务 PR 到 dev，dev 复测通过后走发布 PR 到 main。#13 仅跟踪业务就绪。当前没有生产入口。
CI 使用 Linux amd64、Python 3.11+、JDK 21、Node 22、Maven、Docker Engine 与支持 !reset 的 Compose v2。
MySQL 8.4、Redis 7 和四个临时卷仅用于内部网络。联合夹具用第二套空卷、模拟模型和模拟上传，不装入正式镜像。

## 启用前提

- 默认关闭正式发布。生产部署、审批凭据、SSH 和数据恢复均不在本阶段范围内。
- 先在授权测试仓库核实包权限、不可变 Release、受保护标签、双端摘要回拉、归档保留期与可用容量。
  预算至少计入两端原件、下载压缩包、解包副本、加载镜像和测试卷。以运行实际文件大小和可用空间核实，容量不足禁止发布。
- CI 关键路径预算 5 + 20 + 30 + 30 + 2 = 87 分钟，发布只读等待 120 分钟，每 30 秒检查，作业超时 125 分钟。
  超时查阅 Actions 失败摘要后再核对同一 main 提交。归档不可用时只能完整重跑 CI，禁止重建冒充原件。
- 后续单机 Linux、单后端、外层维护入口、Redis 独占及四个业务卷均待另行授权核实。
  15 分钟排空、10 分钟自动恢复、5 分钟查证是设计目标，尚未实测。

## 本地基线

提交 `66452e639020a07651e447b83f20e2619e20fed9` 与 GitHub dev 一致。Windows、Python 3.12.14、
Java 21、Maven 3.9.4、Node 26.7.0、npm 11.19.0、Docker Desktop Engine 29.7.2、Compose 5.5.0。
分支测试 3 项、离线对账 3 项、CI 指定 Java 测试 38 项、独立检出的 npm ci 与 build 均退出 0。
前端本地 Node 版本与 CI 不同。干净检出用 Dockerfile 指定的 Node 22 构建，两端镜像构建均退出 0。
旧版 Compose 清卷脚本未运行，本机已有容器和卷，不满足空白引擎要求。Redis 测试使用独立随机回环端口和一次性容器。
真实 Actions 和包仓库的验证结果见[隔离验收记录](acceptance.md)。

### 本次 MVP 验证记录

- 本轮审查修订后，基础契约 4 项、发布契约 14 项、安全回归 12 项、交付回归 12 项、工作流策略 3 项、分支策略 3 项和离线对账 3 项均通过，共 51 项。
  两个工作流通过 actionlint 1.7.12。T01 使用 v3 模拟清单得到 3 对版本、6 次模拟构建和 15 个阻断结果。
  Docker Desktop 上前后端运行时 ID 均与配置摘要不同，原件重复加载、配置核对、业务及 HTML/Vue 联合探针复测通过。
  两种 Docker 归档布局和不同镜像存储间的身份差异还使用离线样本验证，未跨两台真实引擎做互操作测试。
  隔离仓库已验证正常签发和同提交补发。局部重跑、权限异常等拒绝路径仍以本地模拟为依据。
- 在干净副本上按 CI 参数各构建一次。使用本地 ZIP 模拟 Actions 传输，后端约 602 MiB、前端约 29 MiB。
  实测解包、校验、Docker 加载、容器身份、常规业务及联合探针、验证文件回读，退出码 0。
  这组数字仅用于估算归档大小，不代表运行时磁盘占用。Docker Buildx 用于从远端独立读取清单摘要。
- 复测曾出现一次 HTML 完成标记缺失，未确定单一根因。增加代理就绪检查并延长异步封面等待后，
  在独立空卷上连续两轮通过，按 CI 参数重建后的验证也通过。本地构建路径仅在构建阶段继承代理，复测退出码 0。
- 2026-12-22 在隔离仓库完成一次真实成对交付和一次同提交补发。首次发布后按摘要回拉成功，补发未重复写入。
  [验收记录](acceptance.md)列出运行编号、版本、摘要及未覆盖场景。原仓库发布与生产部署均未启用。

### US2 审批与受限受理验证记录（T021～T033）

- 离线契约测试共 75 项通过（含 `test_cd_approval.py` 23 项与 `test_cd_workflows.py` 4 项），覆盖 `ci.yml`、`publish.yml` 和 `deploy.yml`。
- `cd_drill.py` 隔离运行 T01（`{'count': 3, 'builds': 6, 'blocked': 15}`）与 T02（`{'count': 21, 'blocked': 27}`）均退出 0，T02-A～F 三方读写与连接计数全量核验通过，未批准与断权时部署凭据读取和 SSH 连接次数均为 0。
- `deploy.yml` 仅暴露 `cd-lab` 隔离空操作执行器（需 `CD_DEPLOY_MODE=lab-noop`），在 US3/US4 完成前禁止真实容器切换。真实 GitHub Environments、独立 GitHub App 与测试主机验收仍待授权。

## 验证镜像交付

从干净检出根目录运行。离线测试不需要 Docker 或 GitHub 令牌。工作流测试使用 yq v4 或 PyYAML。CI 还会下载并核验固定版本的 actionlint 1.7.12。

```bash
python3 -B .github/ci/test_cd_foundation.py
python3 -B .github/ci/test_cd_release.py
python3 -B .github/ci/test_cd_review.py
python3 -B .github/ci/test_cd_delivery.py
python3 -B .github/ci/test_cd_approval.py
python3 -B .github/ci/test_cd_workflows.py
python3 -B .github/ci/cd_drill.py prepare --profile isolated
python3 -B .github/ci/cd_drill.py run --profile isolated --case T01
python3 -B .github/ci/cd_drill.py report --profile isolated --case T01
python3 -B .github/ci/cd_drill.py run --profile isolated --case T02
python3 -B .github/ci/cd_drill.py report --profile isolated --case T02
```

T01 在内存中模拟 Actions、镜像仓库与版本目录，复用正式校验逻辑。预期模拟构建 6 次、登记 3 对、阻断 15 个负例。
T02 在隔离临时目录中联调申请规范化（`jcs-v1`）、基线代次、环境审批与撤销、带外 `known_hosts` SSH 传输、OIDC 与分离只读身份、环境独占锁及受限受理入口，覆盖 T02-A～F（预期 21 项场景、27 个阻断、零越权）。环境配置与主机安装核对见 [environment.md](environment.md) 与 [host-install.md](host-install.md)。
脱敏报告保存在 `target/cd-lab/<演练号>/T01.json` 与 `T02.json`。重新执行先 prepare。缺少 T03～T08 时全量报告应退出 2。

在一次性本地引擎上，`python3 -B .github/ci/compose_check.py` 走本地构建路径。
CI 专用的 `--original` 从同次运行按 ID 下载两份归档，核验 ZIP 摘要、文件白名单、tar 摘要、平台、来源及镜像 ID。
从归档读取镜像配置原文并核对 `configDigest`。加载后的本地 ID 若不等于配置摘要，会重新导出配置核对。
集成容器必须使用当前引擎的加载 ID。跨引擎按配置摘要核对，GHCR 还要按实际清单摘要回拉并检查来源与平台。
起容器时禁用应用拉取与构建。第一组检查数据库、Redis、代理、登录、预览和发布，第二组在空卷上执行联合测试。
清理先比较本次创建记录、引擎、资源 ID 或卷名与创建时间、项目和随机标签。归属异常时停止，人工核对后只处理本次资源。
禁止在业务项目上使用清卷命令。隔离测试不会读取部署环境文件，日常开发继续按[本地说明](../README.md)启动。

引擎检查拒绝自定义 DOCKER_HOST、DOCKER_CONTEXT、DOCKER_CONFIG、TLS 和构建器覆盖。
只允许本机 Unix 套接字或 Docker Desktop Linux 管道。命令显式使用核验过的端点，启动及清理前复查引擎 ID。
若检查失败，停止操作并核对上下文。切勿对已有项目执行清卷命令。

## 发布开关与权限

正式开关保持关闭。以下配置需要仓库管理员另行授权。运行代码不会创建环境、密钥或保护规则。

1. 先在授权测试仓库使用独立的仓库名、数字 ID 和 GHCR 包路径，保护 main、工作流和 `cd-*` 标签。
   限制标签创建与删除，启用不可变 Release。仅给目标仓库授予两端包所需的读写权限，禁止清理正式镜像。
   核实仓库支持 [GitHub Artifact Attestations](https://github.com/actions/attest) 和环境分支保护。
   私有或内部仓库使用此证明功能需 GitHub Enterprise Cloud。不支持时保持关闭，禁止跳过证明。
2. 预先建立与生产隔离的 `release-policy` 环境，在 Selected branches and tags 下仅添加一个 Branch 规则 `main`。
   禁止标签、通配符及管理员绕过。仅在此环境创建 `CD_POLICY_READ_TOKEN`，撤销仓库级或组织级同名副本。
   仅授权当前仓库 Administration 读取权限，供[不可变发布查询](https://docs.github.com/en/rest/repos/repos#check-if-immutable-releases-are-enabled-for-a-repository)使用。
   环境和分支规则用作业自己的 Actions 只读令牌复核。缺失分支类型、规则不唯一或允许管理员绕过均阻止发布。
   环境 API 若未返回 `can_admins_bypass`，脚本无法证明该设置。启用前及权限变更后由管理员在设置页复核并留存记录，无法确认时保持关闭。
3. 仅在隔离验收通过且正式授权后设置仓库变量 `CD_PUBLISH_ENABLED=true`。每个作业均核对开关、仓库和 main。
   下游必须匹配同一次发布的运行 ID、尝试号与 SHA，另外核验 CI 的运行和尝试。单独重跑下游无法沿用旧授权。
   120 分钟从只读轮询开始计时，结果返回时不得超过截止点。普通 gh 调用上限 20 秒，证明验证上限 90 秒。
4. 紧急停发时先关闭变量，立即在 Actions 取消仍在排队及执行中的 Publish verified images，核实运行已经结束。
   变量在作业运行期间可能保留旧值。核对候选镜像、草稿与正式目录，保留证据，禁止覆盖或自动删除。
   如怀疑凭据外泄，另由管理员吊销令牌并审查访问记录。

| 作业 | 权限和职责 |
| --- | --- |
| resolve | 只读核对来源、环境、CI 和已有版本，验证旧证明并按摘要回拉两端 |
| push | 唯一可写 packages 的作业，仅推送已验证的同批原件 |
| attest | 只读访问包和仓库，独占 id-token 与 attestations 写权限，在独立运行器复核原件后证明清单 |
| register | 唯一可写 contents 的作业，再次核验来源、三份附件、两端镜像和草稿，再发布不可变版本 |

所有作业禁用持久化 checkout 凭据，只有 resolve 和 register 引用 release-policy。均无生产凭据与 SSH 权限。

## 补发与历史核验

- GitHub Actions 归档保留 3 天。手动补发只能在 main 上完整重跑发布工作流。源 CI 必须是当前提交的完整 push 复测。
  单端失败仅能补发同一批原件。CI 归档失效且尚未正式登记时，先完整重跑 CI，禁止拼接尝试或覆盖已有清单。
- 版本名为 `sha-<完整提交>`，标签为 `cd-<完整提交>`。新版本三份永久附件为 `release.json`、`config.json`、
  `provenance.json`。清单包含配置摘要、镜像身份、七项 CI 结果及发布工作流身份。
  通过 [gh attestation verify](https://cli.github.com/manual/gh_attestation_verify) 核验附件原始字节、签发工作流、main 分支、提交和托管运行器。
  联机交叉检查仓库 API 的数字 ID、代码白名单、清单和已验证证书中的 `sourceRepositoryIdentifier`。离线校验只确认内容一致。
  历史查询不依赖三天后过期的中间归档。未签发证明的 v1 清单只能检查记录，不作为可信发布来源。
- 新登记使用 v3。历史 v1～v3 按对应版本的服务、平台、检查项、探针和包路径复核，规则变化需要新增版本。
  v3 的 `preparedAt` 是清单生成时间。查询结果的 `attestedAt` 取证明中最早的已验证时间戳，`publishedAt` 取 Release 的 `published_at`。
  v1 无证明，`attestedAt` 为空。v1/v2 清单内的旧时间字段按原格式保留，实际发布时间以查询结果外层为准。
- 仅自动修复来自 github-actions[bot]、标签和目标提交一致的未发布草稿。已存配置须逐字节一致，
  已存清单须对应同一对镜像、配置和 CI 证据。旧清单缺少证明时按清单摘要查询唯一证明并验签。
  缺件逐一补传，随后重新读取全部附件。冲突、损坏、证明不唯一或身份不明时保留现场，由维护者核查，禁止覆盖。
- 在授权隔离机上使用支持上述选项的 GitHub CLI 和已登录的 Docker，仅需仓库、证明和镜像包只读权限。
  `python3 -B .github/ci/register_release.py --inspect <完整SHA>` 核对目录和附件，返回 REGISTERED。
  `python3 -B .github/ci/register_release.py --lookup <完整SHA>` 还会验证证明和镜像，成功返回 VERIFIED。
  两者都不连接生产，均返回 deployable=false。给定目标环境时仅经协议、迁移集合、卷布局与执行器版本兼容检查后才能判为 DEPLOYABLE。
  当前协议为 unavailable，不能用于生产。缺件、身份冲突、权限不足或其他校验失败标记 BLOCKED 并退出非零。
- 不提供清理正式记录的入口。当前版本、上次稳定版本、申请引用版本和其他正式版本均需保留。
  已登记但缺少镜像时停止补发，按原摘要调查原因，禁止重建替换。

## 故障定位与提交范围

`CD_DISABLED`、`CD_SOURCE`、`CD_STALE` 检查开关、来源和运行尝试。
`CD_POLICY` 检查环境规则和令牌，`CD_CI`、`CD_TIMEOUT`、`CD_API` 检查复测状态与超时。
`CD_ARCHIVE`、`CD_IMAGE`、`CD_RECORD`、`CD_SCHEMA`、`CD_PROOF` 分别检查归档、镜像、版本目录、格式和来源证明。
`CD_DRAFT` 表示草稿无法安全补齐，核对草稿 ID、作者、标签、提交、附件及对应证明。
每端推送、草稿写入和正式发布前复查当前 main、CI 运行及其最新尝试，发布后再次读取。两次 API 调用之间仍可能发生变化。
出现 `CD_POSTCHECK` 时版本可能已经发布，立即暂停使用，核对不可变记录与 CI 历史，禁止自动删除或覆盖。
公开输出只保留错误码和固定说明，不粘贴环境变量、令牌、原始异常和部署配置。

本批 PR 关联 #31，按路径选择 .github/ci、两份工作流、deploy/cd、隔离夹具、相关说明与本需求规格。
Spec Kit 初始化文件及本地工具配置另行审阅，避免全量暂存。提交前核对 `git diff --cached --name-status` 和 `git diff --cached --check`。
