"""Pre-audit request preparation and review summary (T026).

Reads only registered release records and redacted audit files through a dedicated
read-only identity. Never probes production, never reads deployment SSH keys and never
writes audit bindings itself.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path

import _cd
from cd import baseline as bl
from cd import request as rq
from cd import review as rv
from cd.records import require
from delivery_errors import fail, stage

# Versioned scope templates. Every template fixes the exact boundaries for backup,
# isolated restore, full reconciliation and dedicated probes.
SCOPE_TEMPLATES = {
    "scope-v1": (
        dict(resource="table:app", scope="all-rows", access="backup-read",
             impact="维护窗口内只读导出应用与额度表", recovery="保留快照不写生产库"),
        dict(resource="redis:quota", scope=rq.REDIS_SCOPE, access="backup-read",
             impact="冻结后对独占 Redis 实例生成完整 RDB", recovery="不覆盖运行实例数据"),
        dict(resource="volume:code_output", scope="manifest", access="reconcile-read",
             impact="冻结前后对源码卷逐文件核对清单", recovery="只读校验不改用户文件"),
        dict(resource="volume:code_deploy", scope="manifest", access="reconcile-read",
             impact="冻结前后对发布卷逐文件核对清单", recovery="只读校验不改用户作品"),
        dict(resource="table:app", scope="restore-zone", access="isolated-restore",
             impact="仅在受控隔离恢复区验证四类备份还原", recovery="校验结束清理隔离区，禁止覆盖生产"),
        dict(resource="table:user", scope="test-account", access="probe-write",
             impact="仅使用专用测试账号与临时前缀执行验收探测", recovery="探测结束后按白名单清理临时数据"),
    ),
}


def expand_scope(template_version, environment):
    require(template_version in SCOPE_TEMPLATES, "unknown scope template")
    require(environment in rq.ENVIRONMENTS, "unknown environment")
    return [dict(item, environment=environment) for item in SCOPE_TEMPLATES[template_version]]


def _check_release(action, release_record, main_sha, history):
    require(type(release_record) is dict, "release missing")
    require(release_record.get("status") == "VERIFIED", "release not verified")
    sha = release_record.get("sourceSha")
    require(type(sha) is str and len(sha) == 40, "release sha")
    release_id = release_record.get("releaseId")
    require(release_id == "sha-" + sha, "release id")
    if action == "deploy":
        require(sha == main_sha, "deploy requires current main release")
    else:
        require(release_id in history, "rollback/recover requires a previously stable release")
    images = release_record.get("images") or {}
    require(set(images) == {"backend", "frontend"}, "release images incomplete")
    target = dict(releaseId=release_id, manifestDigest=release_record.get("manifestDigest"),
                  backend=images["backend"].get("digest"), frontend=images["frontend"].get("digest"))
    config = release_record.get("config")
    require(type(config) is dict, "release config missing")
    return target, config


def prepare(*, preaudit_reader, release_record, main_sha, stable_history, action, environment,
            initiator, source, window, maintenance, expires_at, created_at, scope_template="scope-v1",
            incident_ref=None, waived_checks=None, return_permit=None):
    """Build and validate one request archive using only redacted audit data and verified releases."""
    require(action in rq.ACTIONS, "action")
    exported_baseline = preaudit_reader.read_baseline(environment["name"])
    policy = preaudit_reader.read_policy(environment["id"])
    bl.ready(exported_baseline)
    rv.validate_policy(policy)
    require("private" not in exported_baseline, "unredacted baseline refused")
    if policy["mode"] == "personal":
        require(initiator["id"] == policy["owner"], "personal mode belongs to its owner")
    target, config = _check_release(action, release_record, main_sha, set(stable_history))
    if action == "recover":
        recovery = None
        if return_permit is not None:
            recovery = dict(releaseId=exported_baseline["stableVersion"], config=exported_baseline["config"],
                            permit=return_permit["permit"], checks=list(return_permit["checks"]))
    else:
        require(incident_ref is None and not waived_checks, "waivers only allowed for recover")
        recovery = dict(releaseId=exported_baseline["stableVersion"], config=exported_baseline["config"],
                        permit="RETURN_ONCE", checks=["containers", "data", "business"])
    fields = dict(
        schemaVersion=1,
        createdAt=created_at,
        source=source,
        requestId=f"{source['repositoryId']}-{source['runId']}",
        initiator=initiator,
        action=action,
        environment=environment,
        expectedBaseline=bl.expectation(exported_baseline),
        target=target,
        recoveryTarget=recovery,
        config=config,
        dataOperations=expand_scope(scope_template, environment["name"]),
        approvalMode=policy["mode"],
        approvalPolicyVersion=policy["version"],
        incidentRef=incident_ref if action == "recover" else None,
        waivedChecks=list(waived_checks) if (action == "recover" and waived_checks) else [],
        maintenanceWindow=window,
        maintenance=maintenance,
        digestRule=rq.RULE,
        expiresAt=expires_at,
    )
    req = rq.build(fields)
    bl.check_request(req, exported_baseline)
    raw = rq.encode(req)
    checksum = hashlib.sha256(raw).hexdigest()
    return dict(request=req, raw=raw, sha256=checksum)


def verify_registered_binding(preaudit_reader, raw, archive_id):
    """Pre-audit read-only checks the binding written by the protected archive job."""
    req = rq.parse(raw)
    bound = preaudit_reader.read_binding(req["requestId"])
    require(bound is not None, "binding not recorded")
    verified = rq.verify_binding(raw, bound, archive_id)
    return verified, bound


def render_summary(req, bound):
    """Markdown summary displayed on the approval page. Strictly redacted."""
    req = rq.validate(req)
    require(bound["requestId"] == req["requestId"] and bound["digest"] == req["digest"], "binding mismatch")
    info = rq.summary(req)
    lines = [
        f"## 变更申请审阅摘要 · `{info['申请号']}`",
        "",
        f"- **动作**：`{info['动作']}`",
        f"- **运行身份**：仓库 `{req['source']['repositoryId']}` · 运行 `{req['source']['runId']}` · 尝试 `{req['source']['attempt']}` · 提交 `{req['source']['sha']}`",
        f"- **唯一归档**：ID `{bound['archiveId']}` · SHA-256 `{bound['archiveSha256']}`",
        f"- **申请摘要（{req['digestRule']}）**：`{info['申请摘要']}`",
        f"- **审批模式**：{info['审批模式']}",
        f"- **目标环境**：{info['环境']}",
        f"- **原版本与代次**：{info['原版本']}",
        f"- **目标版本**：{info['目标']}",
        f"- **配置版本**：{info['配置']}",
        f"- **维护窗口**：{info['维护窗口']}（过期 `{info['过期时间']}`）",
        f"- **维护原因**：{req['maintenance']['reason']}",
        f"- **维护影响**：{req['maintenance']['impact']}",
        f"- **风险说明**：{req['maintenance']['risk']}",
        f"- **安全解锁范围**：{req['maintenance']['unlockScope']}",
        f"- **恢复目标与返回条件**：{info['恢复目标']}（明确排除业务数据自动恢复）",
    ]
    if req["recoveryTarget"] is not None:
        lines.append(f"- **恢复复验项**：`{', '.join(req['recoveryTarget']['checks'])}`")
    if req["action"] == "recover":
        lines.append(f"- **故障说明引用**：`{req['incidentRef']['id']}` (`{req['incidentRef']['digest']}`)")
        lines.append("- **允许豁免的原版检查**：" + ", ".join(f"`{w}`" for w in info["故障例外"]))
    lines.extend(["", "### 数据操作授权边界", "", "| 环境 | 资源 | 范围 | 读写方式 | 用户影响 | 恢复措施 |",
                  "| --- | --- | --- | --- | --- | --- |"])
    for item in req["dataOperations"]:
        lines.append(f"| `{item['environment']}` | `{item['resource']}` | `{item['scope']}` | "
                     f"`{item['access']}` | {item['impact']} | {item['recovery']} |")
    return "\n".join(lines) + "\n"


def _run_noop_cli(args):
    """Isolated US2 no-op runner used by deploy.yml before US3/US4 are wired."""
    if os.environ.get("CD_DEPLOY_MODE", "disabled") != "lab-noop":
        raise ValueError("CD_DISABLED")
    require(os.environ.get("GITHUB_REF") == "refs/heads/main", "CD_SOURCE")
    require(os.environ.get("GITHUB_RUN_ATTEMPT") == "1", "CD_STALE")
    require(args.action in rq.ACTIONS, "CD_SOURCE")
    if args.stage == "preaudit":
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"stage": "preaudit", "mode": "lab-noop", "action": args.action}),
                       encoding="utf-8")
        print("PREAUDIT_NOOP_READY")
    elif args.stage == "execute":
        print("NOOP_EXECUTOR_ONLY: real container switch is disabled until US3/US4 pass")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", required=True, choices=("preaudit", "execute"))
    parser.add_argument("--action", required=True, choices=rq.ACTIONS)
    parser.add_argument("--output", default="target/cd-deploy/request.json")
    parsed = parser.parse_args()
    try:
        with stage("CD_SOURCE"):
            _run_noop_cli(parsed)
    except Exception as error:
        fail(error, "CD_SOURCE")
