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

若 dev 和远程已分叉，请先核对差异，避免强制重置。每项工作使用独立分支。

| 类型 | 分支示例 | 提交示例 |
| --- | --- | --- |
| 新功能 | `feat/vue-build-status` | `feat(app): 展示 Vue 构建进度` |
| 修复 | `fix/model-quota` | `fix(ai): 区分供应商额度不足与网络错误` |
| 维护 | `chore/update-deps` | `chore(deps): 更新测试依赖` |
| 自动化 | `ci/build-checks` | `ci: 验证前后端镜像构建` |

提交和 PR 标题采用 Conventional Commits。每次只暂存相关文件，检查 `git diff --cached`。不要提交密钥、真实环境配置或构建产物。

## 2. 通过 PR 集成到 dev

执行 `git push -u origin HEAD`，创建 PR 时明确选择目标分支 `dev`。说明改动、关联 Issue、验证结果和影响范围。建议使用 Squash and merge，将一个任务整理成一条语义清晰的提交。

CI 检查分支流向，使用 Java 21 执行 5 个隔离测试类并打包，用 Node 22 执行 npm ci、类型检查和 Vite 构建。以上通过后分别构建两个 Docker 镜像。增加独立测试类时同步维护工作流里的 Maven 测试清单。真实外部服务集成测试另行安排。

## 3. 从 dev 发布到 main

1. 在 dev 完成集成测试，核对本批次所有变更。涉及应用生成或部署时，验证预览、发布链接和封面截图。
2. 从本仓库的 `dev` 向 `main` 新建发布 PR，标题示例为 `chore(release): 发布 Vue 构建状态改进`。列出版本范围、测试结果和回退方案。
3. 等待最新提交的所有检查通过。若发现问题，从 dev 创建修复分支，经 PR 合入 dev，发布 PR 会重新验证。
4. 使用 Create a merge commit 保留 dev 的提交历史。合并后保留 dev。生产部署另行执行，CI 不上传镜像、不连接服务器。

## 仓库设置

推荐把默认分支设为 `main`。为 main 和 dev 分别启用要求通过 PR 合并和必需状态检查的分支规则，禁止强推和删除。将下列检查设为必需项。

- `Branch policy`
- `Java 21 / Unit tests and package`
- `Node 22 / Type check and build`
- `Docker / backend`
- `Docker / frontend`

工作流会对违规的 PR 报错。阻止直接推送或带失败检查合并需要 GitHub 分支规则生效。
