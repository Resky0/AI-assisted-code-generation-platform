# T001～T020 镜像交付隔离验收

**结论**　首次成对发布和同提交补发均通过。2026-12-22 在 [Resky0/codegen-cd-acceptance](https://github.com/Resky0/codegen-cd-acceptance) 完成发布，12 月 23 日复核。时间采用上海时区。关联[需求 #31](https://github.com/Resky0/AI-assisted-code-generation-platform/issues/31)。

## 验收范围

原仓库的基线为 `66452e639020a07651e447b83f20e2619e20fed9`。验收包含该基线上的本地 MVP 改动，未向原仓库推送。独立快照使用仓库 ID `1507264707` 和专用的 GHCR 测试包，替换了本地密码默认值，排除了非构建文档、开发环境文件和本机工具配置。验收提交与原仓库提交不能互换。

验收仓库的 `dev` 和 `main` 要求 PR 及 CI gate，`cd-*` 标签禁止改写和删除。`release-policy` 仅允许 `main` 分支，禁止管理员绕过。策略令牌仅在该环境配置。本次测试未涉及生产审批、SSH、主机、业务数据卷或生产密钥。

## 可追溯的运行

| 阶段 | 运行证据 | 观察结果 |
| --- | --- | --- |
| 任务分支合入 dev | [PR #1](https://github.com/Resky0/codegen-cd-acceptance/pull/1) · [CI](https://github.com/Resky0/codegen-cd-acceptance/actions/runs/51084746201) | 7 项检查和 8 项业务探针通过 |
| dev 推送复测 | [CI](https://github.com/Resky0/codegen-cd-acceptance/actions/runs/51089660048) | 合并提交独立验证通过 |
| dev 合入 main | [PR #2](https://github.com/Resky0/codegen-cd-acceptance/pull/2) · [CI](https://github.com/Resky0/codegen-cd-acceptance/actions/runs/51091260767) | 独立核对 PR 运行，与同提交的 dev 推送分开 |
| main 推送复测 | [CI 第 1 次尝试](https://github.com/Resky0/codegen-cd-acceptance/actions/runs/51093354600/attempts/1) | 7 项检查、8 项探针及两端原件归档核对通过，23:23:26 完成 CI gate |
| 自动发布 | [发布运行](https://github.com/Resky0/codegen-cd-acceptance/actions/runs/51093354655) | 只读核验于 23:16:59 开始，推送作业于 23:23:42 启动，晚于 CI gate 16 秒。两端回拉、证明签发和登记成功 |
| 同提交补发 | [手动触发完整工作流](https://github.com/Resky0/codegen-cd-acceptance/actions/runs/51096049306) | resolve 成功，push、attest、register 全部跳过。仓库仅有 1 个 Release |

## 版本与原件

[不可变 Release 493071502](https://github.com/Resky0/codegen-cd-acceptance/releases/tag/cd-9fc7390ca197acf1a51d546b0be9ef7126ea2537) 于 23:26:39 发布，对应隔离 main 提交 `9fc7390ca197acf1a51d546b0be9ef7126ea2537`。镜像仓库和清单摘要如下。

| GHCR 测试包 | 清单摘要 |
| --- | --- |
| `ghcr.io/resky0/codegen-acceptance-backend` | `sha256:720c72fc7c06be98513d6ed05f24732478f2d0f7d4e087977cc071442ea28556` |
| `ghcr.io/resky0/codegen-acceptance-frontend` | `sha256:d7534d4023b438741014f2858b6ce45a4634b987c51f68069b1b54ac7575ac8b` |

补发后独立下载三份附件，核对附件 ID 和原始字节摘要，使用验收快照的校验器重新验证来源证明。v3 清单中的构建证据与 main 的 CI 证据逐项相同。发布时间、证明时间、版本及附件均未变。

| 附件 | GitHub ID | SHA-256 |
| --- | --- | --- |
| `config.json` | 922363014 | `422a9b1646548072bf4c83b458169c43465ca7bb13dc161ecc61593ef94de53b` |
| `release.json` | 922363016 | `f57f701d9ef63953130fe56a8536bdc246a17608da4d2205bce96119adb500ed` |
| `provenance.json` | 922363017 | `7788342ef03d6beb772624b63f610a0138134ab322a0b3b90bcd29bc168eba88` |

## 收尾与限制

- 验收仓库的临时发布开关已关闭，原仓库仍未启用。公开验收仓库、测试包和不可变版本保留供复核。后续再启用须单独授权并确认专用令牌有效。
- 51 项本地回归和 T01 演练通过。三个版本、六次构建和十五个阻断场景属于本地模拟。本轮在线实测覆盖一个版本和同提交补发，未在远端破坏镜像、注入权限故障或执行局部重跑。
- 隔离仓库的权限、容量及包归属不能代替原仓库的上线前核查。生产部署和回滚能力从 T021 起另行实施，验收结果不构成生产授权。
