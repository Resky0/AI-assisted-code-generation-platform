# 开发与发布流程

`main` 保存通过测试的生产版本，`dev` 是日常集成分支。两者都通过 Pull Request（PR）更新。分支名称区分大小写，团队统一使用小写 `dev`。旧的 `master` 及部署优化分支保留历史。

## 1. 从最新 dev 开始

先确认工作区干净。首次没有本地 dev 时，执行 `git fetch origin`，再用 `git switch --track origin/dev` 建立跟踪分支。有本地 dev 时按下面的流程操作。

```bash
git status --short --branch
git fetch origin
git switch dev
git merge --ff-only origin/dev
git switch -c feat/vue-build-status
```

若 dev 和远程已分叉，请先核对差异，避免强制重置。每项独立需求从最新 `dev` 切出一个任务分支。有关联的需求先完成前置 PR 并等待 `dev` 复测，再切出下一个分支。

| 类型 | 分支示例 | 提交示例 |
| --- | --- | --- |
| 新功能 | `feat/vue-build-status` | `feat(app): 展示 Vue 构建进度` |
| 修复 | `fix/model-quota` | `fix(ai): 区分供应商额度不足与网络错误` |
| 维护 | `chore/update-deps` | `chore(deps): 更新测试依赖` |
| 自动化 | `ci/build-checks` | `ci: 验证前后端镜像构建` |

提交和 PR 标题采用 Conventional Commits。每次只暂存相关文件，检查 `git diff --cached`。不要提交密钥、真实环境配置或构建产物。

## 2. 通过 PR 集成到 dev

执行 `git push -u origin HEAD`，创建 PR 时明确选择目标分支 `dev`。说明改动、关联 Issue、验证结果和影响范围。使用 Squash and merge，将一个任务整理成一条语义清晰的提交。

CI 检查分支流向，使用 Java 21 执行 工作流清单中当前分支已有的隔离测试类并打包，用 Node 22 执行 npm ci、类型检查和 Vite 构建。以上通过后分别构建两个 Docker 镜像。增加独立测试类时同步维护工作流里的 Maven 测试清单。CI 还会用独立的 Compose 项目验证 MySQL 业务表、Redis 读写、登录与应用创建、预览及发布目录。测试不加载本机部署密码，也不调用模型或对象存储。真实外部服务集成测试另行安排。

PR 必须来自同一仓库。任务分支必须包含目标 `dev` 的当前提交。如果基线发生变化，先在任务分支同步 `origin/dev` 并重新测试。Git 可以验证提交祖先关系，分支创建时的操作仍需按上述步骤执行。

本地可在仓库根目录运行 `python3 -B .github/ci/test_branch_policy.py` 和 `python3 -B .github/ci/compose_check.py`。后者需要 Docker Compose 支持 `!reset`，会构建测试镜像、创建随机命名的服务和卷，并在结束后清理该测试项目。

## 3. 从 dev 发布到 main

1. 等待最新 dev 提交对应的 push CI 全部通过（包括 Compose integration），核对本批次所有变更。涉及应用生成或部署时，验证预览、发布链接和封面截图。
2. 从本仓库的 `dev` 向 `main` 新建发布 PR，标题示例为 `chore(release): 发布 Vue 构建状态改进`。列出版本范围、测试结果和回退方案。
3. 等待最新提交的所有检查通过。若发现问题，从 dev 创建修复分支，经 PR 合入 dev，发布 PR 会重新验证。
4. 使用 Create a merge commit 保留 dev 的提交历史。合并后保留 dev。合并到 main 后自动复测。CI 将两端镜像归档到本次 Actions 运行，集成作业加载同一批原件。正式镜像发布由独立工作流控制，默认关闭，不连接生产服务器。

镜像交付变更关联 [#31](https://github.com/Resky0/AI-assisted-code-generation-platform/issues/31)。按[隔离验证说明](deploy/cd/README.md)运行契约测试和 T01。部分重跑的产物不能混用，需要重新运行全部 CI 作业。

## 仓库设置

默认分支为 `main`。对 `main` 和 `dev` 启用 GitHub 规则集，要求 PR、禁止强推和删除，并将以下检查绑定 GitHub Actions。规则适用于管理员，无需额外人工审批。

- `Branch policy`
- `Java 21 / Unit tests and package`
- `Node 22 / Type check and build`
- `Docker / backend`
- `Docker / frontend`
- `Compose integration`
- `CI gate`

`dev` 要求任务 PR 跟上最新基线。`main` 保留发布合并提交，所以无需把合并提交反向并入 `dev`。发布 PR 必须来自本仓库 `dev`，CI 会核对其确切提交已通过 push 集成流程，且预合并结果与已测试的文件树一致。如果过早发起发布 PR，等待集成成功后重跑发布检查。
