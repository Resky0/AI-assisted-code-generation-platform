# 持续交付技术调研与决策

**日期** 2026-12-20　**依据** [需求规格](spec.md) · [章程](../../.specify/memory/constitution.md) · 本地基线 `66452e6`

## 调研结论

本阶段只核查了仓库文件与官方资料。表内“验证条件”是实施阶段的放行条件，未读取生产配置或访问目标主机。

| 设计问题 | 已定选择 | 需要验证的现场条件 |
| --- | --- | --- |
| 两个作业如何证明使用同一镜像 | 同次 CI 归档传递，按镜像 ID 和远端摘要分别验真 | 主机 CPU 架构、归档容量和下载时间 |
| 谁能批准哪个版本 | 主分支手动发起，环境审批绑定单次申请 | 指定审批人、分支限制、管理员绕过已关闭 |
| 首次如何保护没有维护功能的旧版 | 单独授权接管并登记基线，常规发布禁止兼任接管 | 网关能封写、旧版能证明空闲且可恢复 |
| 何时允许切换和回退 | 主机独占、应用停收、四类备份还原、验证后恢复流量 | 卷标识、恢复空间、依赖兼容性和实际耗时 |
| 如何处理不确定结果 | 持久记录、只读核实，未知状态转人工 | 主机记录独立于应用卷，告警通道可达 |

## D1　先等主分支复测完成，再发布原件

**决定**　单独的 `publish.yml` 随 `main` 推送启动。无写权的等待作业只查询同仓库
`ci.yml` 的 `push` 运行，绑定 `main`、完整 SHA、运行 ID 和尝试号。确认运行已完成、
结论成功且全部七项通过才授予后续作业各自的写权限。镜像和集成串行后的作业预算为 87 分钟，采用 120 分钟等待和 125 分钟作业超时，超时告警，见[发布契约](contracts/release.md)。
工作流失败后可重新核对同一提交已成功的最新完整 CI。过期提交不能靠重跑冒充当前版本。

**依据**　[现有 CI](../../.github/workflows/ci.yml) 按分支取消在途运行。
独立工作流避免发布依赖自身最终结论。按主分支提交区分 CI 并发组，对正式发布关闭在途取消。
部署还需主机锁，因为 Actions 并发队列可能替换等待项。
参见 [运行查询](https://docs.github.com/en/rest/actions/workflow-runs) 和
[并发语义](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)。

**备选**　把发布放在 `CI gate` 后的同一工作流可以减少查询，但发布时整个 CI 尚未得出最终结论。
`workflow_run` 受默认分支上下文影响，且可获得上游没有的写权限。
本仓库默认分支为 `dev`，不采用跨信任边界执行上游产物的方案。
见 [GitHub 事件说明](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)。

## D2　让经过测试的两个镜像构成一个版本

**决定**　首期按单一目标平台构建，初选 `linux/amd64`，接管时校验。两个镜像作业分别导出归档，
集成作业加载同一批归档，禁止重建或替换。集成通过的原件推送 GHCR 后按远端摘要回拉，
核对平台和镜像 ID。正式索引采用 GitHub 不可变 Release 的脱敏清单附件，以完整提交唯一命名。
主机以清单中两条摘要引用拉取。只对完整、已发布、可核验的清单开放审批。

**依据**　[当前集成入口](../../.github/ci/compose_check.py) 使用 `--build`，
[后端镜像](../../Dockerfile) 还会安装运行依赖，重复构建可能产生不同内容。
归档校验值用于传输，本地 ID 用于核对镜像配置，仓库摘要固定远程清单。三个值不能相互代替。
依据 [Docker 跨作业传递](https://docs.docker.com/build/ci/github-actions/share-image-jobs/)、
[GHCR 授权与按摘要拉取](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)
及 [不可变发布](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases)。

**备选**　仅靠同名标签无法保证两个仓库同时更新。先推镜像再提交清单允许单端残留，
但残留不可部署。Release 保护范围不包含 GHCR 镜像本身，仍需保留策略和部署前复核。
未启用不可变发布或无法承受归档容量时停止启用，不静默退回浮动标签。

## D3　审批与主机权限分离

**决定**　升级、主动回退和故障恢复共用一个手动入口。工作流必须存在于默认分支 `dev`，
只准以 `refs/heads/main` 执行。审批前只读脱敏档案。只让执行作业引用 `production`，
环境只允许 `main` 分支，不允许同名标签。指定审批人，禁止管理员绕过，拒绝重跑复用审批。
默认按团队模式禁止自批。个人维护者须事先显式启用个人模式并登记策略版本，仍需逐次批准。策略不明或变化时停止。
环境审核历史用于核实原决定。批准后的撤销采用独立受保护的追加记录，复查时点和恢复许可见[部署契约](contracts/deployment.md)。

**依据**　环境审批控制作业和环境密钥的可用时点。它本身不冻结业务版本，
因此申请摘要、审批记录、主机复核缺一不可。多个指定审阅人中一人同意即可，
发起人字段不能代替审批证据。参见 [手动触发](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)、
[环境保护](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments)、
[审批记录](https://docs.github.com/en/rest/actions/workflow-runs#get-the-review-history-for-a-workflow-run)
和 [工作流保护](https://docs.github.com/en/actions/reference/security/secure-use)。

**备选**　直接以合并审批充当生产授权违反章程。单在工作流内判断分支也挡不住环境配置错误。
上线前必须以隔离仓库证明错误分支、拒绝、重放不会取得生产权限，分阶段撤销能阻止后续未授权动作。

## D4　主机负责执行，SSH 只提交受限请求

**决定**　独立受限密钥、带外登记主机公钥、强制命令和 `restrict`。非特权账号只可向主机预装且由管理员维护的
本地服务提交结构化申请、查询本次进度。执行服务独立于 SSH 会话，保留主机锁和操作日志。
受保护作业附带面向该主机的一次性 GitHub OIDC 证明，主机通过受维护的验证库复核工作流身份。
主机用独立短期只读身份核验原始申请、审批和版本，单独读取撤销记录。不得复用包凭据或信任调用方自报的审批。
原作业身份过期后只读脱敏档案，查主机须另批只读范围。

**依据**　Docker 组具备主机级管理能力。断开连接不证明操作失败。参考
[Docker 权限说明](https://docs.docker.com/engine/install/linux-postinstall/)、
[OpenSSH 密钥限制](https://man.openbsd.org/sshd.8#AUTHORIZED_KEYS_FILE_FORMAT)、
[主机身份校验](https://man.openbsd.org/ssh_config.5#StrictHostKeyChecking)、
[GitHub OIDC 声明](https://docs.github.com/en/actions/reference/security/oidc)。

**备选**　不向普通部署用户开放 Docker 套接字或任意远程脚本。也不将公有仓库的通用 CI 运行器安装在生产主机。
额外的受限执行服务负责断连、串行和二次校验，不参与业务请求。

## D5　暂停准入与结算完成必须同时可证明

**决定**　以应用内写入准入和主机维护标记配合独立入口维护页。新写入、后台子作业登记和关闭准入必须串行判定。
等待任务、工具、构建、截图、实时结算与持久化全部收尾。双端状态矛盾或未知即不切换。维护中重启必须先核对持久标记、任务及结算证据，内存归零不能证明排空。满足[排空证据](contracts/readiness.md)的历史待对账单独保留，不视为在途结算。

**依据**　[GenerationTasks](../../src/main/java/com/resky/yuaicodemother/generation/GenerationTasks.java)
可能先发终态再重试落库，启动时还会处理遗留任务。
[AppServiceImpl](../../src/main/java/com/resky/yuaicodemother/service/impl/AppServiceImpl.java)
在应用发布时另有构建、复制和异步封面回写。
[成本服务](../../src/main/java/com/resky/yuaicodemother/service/impl/AiCostControlServiceImpl.java)
存在更新或释放失败只记告警的路径。实施时必须补充可核实的收尾结果。
已落账的 `PENDING` 按[预算规则](../../deploy/token-control.md)保留，不推断为零消耗。

**备选**　仅等 SSE 断开、仅查任务表、固定等待若干秒均有竞态。新旧实例并行会触发旧任务恢复和重复写入风险，
遵守[单实例约束](../../deploy/generation.md)。

## D6　数据留在原卷，回滚只切程序与兼容配置

**决定**　保留项目名、网络和四个实卷。生产覆盖文件清除应用构建指令，显式引用已存在的外部卷。
锁定写入后生成同一恢复点的 MySQL 事务一致性备份、Redis 7 已完成的 RDB 快照及两份文件归档，
在授权的隔离恢复区验证。恢复应用时不改写业务数据。
[RDB 是整个数据集的时间点快照](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)，
键前缀许可不足以授权整实例备份。首期要求平台独占且明确批准全实例，现场归属未经核实则停用自动备份与换版。

**依据**　[Compose 外部卷](https://docs.docker.com/reference/compose-file/volumes/) 缺失时会报错，
[覆盖文件](https://docs.docker.com/reference/compose-file/merge/)可清除构建配置。
[MySQL 8.4 备份](https://dev.mysql.com/doc/refman/8.4/en/mysqldump.html) 的单事务一致性有存储引擎和 DDL 限制。
[Redis 持久化](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)区分快照与追加日志。
按当前 Redis 7 能力规划，不能直接打包正在变化的 AOF 文件。

**备选**　创建新 Compose 项目可能指向空卷。将整个数据目录退回旧版会覆盖上线以来的新增作品。
数据库迁移及数据恢复走独立授权流程，要求明确受影响记录、增量补偿、还原和复核步骤。

## D7　健康与业务验收分别判定

**决定**　保留进程存活检查，增加依赖就绪和经站点网关的业务复验。发布前后复用同一组许可样本，
以对账差异、下载内容和页面标记识别“返回成功但内容错误”。
停收前只读检查。备份与隔离还原通过后再做按操作类型验收原版，比较全部授权文件的摘要。仅在能够证明写入尚未开放时考虑自动恢复。

**依据**　[HealthController](../../src/main/java/com/resky/yuaicodemother/controller/HealthController.java)
只返回固定值。[现有探针](../../.github/ci/probe.cjs) 会注册用户、创建应用并写入卷，
[Compose 等待机制](https://docs.docker.com/reference/cli/docker/compose/up/)只等待服务运行或健康。

**备选**　容器全绿不足以放行。现有写入探针和[封面联合测试](../../deploy/cover-smoke.md)只用于隔离环境，
生产不发起真实生成，不写用户作品。

## D8　跨仓库独立取证

**决定**　应用仓库的[默认令牌](https://docs.github.com/en/actions/concepts/security/github_token)受仓库范围限制。
预审、获批执行和主机分别使用专用只读 GitHub App 身份，按[安装令牌说明](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app)
限制审计仓库 ID 和 `contents: read`。写入流程单独授权。安装范围、过期、轮换、读失败和越权拒绝均须在隔离仓库验证。

**取舍**　不复用个人长期令牌、GHCR 凭据或生产 SSH 密钥。审批前只读脱敏记录。缺少独立身份时停止，禁止降级到缓存。

## D9　统一申请摘要

**决定**　普通 JSON 输出依赖键顺序及序列化实现。采用 [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785.html) 的规范化规则和 UTF-8，
业务集合先排序，摘要自身与事后生成的归档 ID 分开处理，详见[模型第 5 节](data-model.md)。
通过固定样本和预期字节及摘要核对三方实现，避免仅以同一实现重复运行作为一致性证据。

**实现偏离说明（jcs-v1）**　`jcs-v1` 数据域已排除浮点数且大整数以十进制字符串传递，不涉及 ES6 浮点序列化。
为保持 CI 交付脚本零第三方 pip 依赖，在 `deploy/cd/jcs.py` 使用 Python 标准库实现受限 RFC 8785：按 UTF-16 码元排序键名（3.2.3）、
仅接受精确安全整数与合法 UTF-8，拒绝浮点、NaN/Infinity、孤立代理字符、重复键与 BOM，并以 RFC 8785 3.2.2/3.2.3 向量及独立标准 JSON 序列化结果交叉验证。

## D10　区分正常回退与指定故障恢复

**决定**　健康原版可主动回退。有已知业务故障时，普通回退会被原版验收阻断，须另提 `recover`，
逐项批准原版检查例外。三类操作均使用当前可信执行器。原版例外不能延伸到目标和恢复复验。

**取舍**　禁止通用跳过检查开关。保留数据、任务、权限及目标验收门禁。返回故障原版须有明确许可和更安全的证据，
否则人工处置。用 T05、T06 分别验证故障阶段、返回上限和新增作品完整性。
