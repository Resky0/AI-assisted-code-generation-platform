# 主机受限受理入口与隔离通道安装说明（T031）

适用 [操作契约](../../specs/001-continuous-delivery/contracts/deployment.md) 第 3 节与调研 D4。默认仅在隔离测试主机验证，**生产环境保持禁用**。

## 1. 账号与权限隔离

- **SSH 提交账号（`cd-submit`）**：
  - 仅用于接收来自 GitHub Actions 受保护作业的结构化 JSON 请求。
  - **严禁加入 `docker` 组**，无 sudo 权限，无交互 Shell（登录 Shell 设为 `/usr/sbin/nologin` 或仅允许 `authorized_keys` 强制命令）。
  - `~/.ssh/authorized_keys` 每把部署公钥必须绑定 `restrict,command="/usr/local/libexec/cd-submit-bridge"`，禁用 PTY、端口转发、Agent 转发和 X11 转发。
- **主机执行服务账号（`cd-executor`）**：
  - 由 `systemd` 独立托管（`cd-executor.service`），与 SSH 会话解耦。SSH 断连不会终止执行器，也不会释放环境独占锁。
  - 状态目录 `/var/lib/cd-executor` 权限 `0700` 归属 `cd-executor`，与四个业务卷物理分离，用于持久保存环境锁、已消费申请号、操作意图/结果日志和完整基线。
  - 依赖隔离安装：`python3 -m venv /opt/cd-executor/venv` 并按 `deploy/cd/requirements.txt` 安装固定版本的 `PyJWT` 与 `cryptography`。

## 2. 受限本机通道与消息边界

- `cd-executor.service` 监听受限 Unix 域套接字 `/run/cd-executor/intake.sock`（权限 `0660`，属主 `cd-executor`，属组 `cd-submit`）。
- `/usr/local/libexec/cd-submit-bridge` 仅从标准输入读取最多 `65536` 字节 UTF-8 载荷，原样转发给本机套接字并回传脱敏应答，绝不拼接 Shell 命令。
- 仅接受 `submit` 与 `status` 两种指令，顶层与载荷字段严格白名单校验：
  - `submit`：提交归档原文、原归档 ID 与一次性 OIDC 令牌；主机独立验签、重算 JCS 摘要、用分离的短期只读身份核对归档绑定/审批/撤销/镜像，再校验基线并落锁。受理回执返回 `ACCEPTED` 或 `ALREADY_ACCEPTED`，**不代表上线成功**。
  - `status`：仅返回原申请的脱敏状态，要求未过期的同一原始运行 OIDC 身份，无副作用；跨申请查询或原身份过期后立即拒绝。

## 3. 带外主机指纹与独立只读核查

- **带外 `known_hosts`**：管理员在宿主机直接读取公钥指纹后通过带外渠道登记到受保护环境配置中；`ssh_client.py` 强制 `StrictHostKeyChecking=yes` 并在写入临时私钥前先核对指纹，未知指纹立即中止。
- **独立只读现场核查**：原部署运行身份过期后，值班人先查脱敏审计索引；若需现场核查，须经独立审批并通过单独的只读查证通道导出脱敏状态，**绝不复用 `cd-submit` SSH 身份**，也不在受理入口增加解锁、重放或读取业务内容的命令。
