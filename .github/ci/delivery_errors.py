"""Only closed error codes and fixed guidance may enter workflow output."""
import os
import subprocess
from contextlib import contextmanager
from pathlib import Path

MESSAGES = {
    "CD_DRAFT": "草稿身份或附件不一致，请核对后人工处置，禁止覆盖",
    "CD_POSTCHECK": "发布后状态异常，立即暂停该版本使用并核查实际发布记录",
    "CD_DISABLED": "发布开关已关闭",
    "CD_SOURCE": "发布工作流、仓库或分支不符合要求",
    "CD_STALE": "授权与当前提交或尝试不匹配，请完整重跑发布工作流",
    "CD_CI": "主分支 CI 来源、七项检查或复测尝试不符合要求",
    "CD_TIMEOUT": "CI 等待超时，请核对复测状态后再补发",
    "CD_POLICY": "请核对 release-policy 只读令牌和不可变发布设置",
    "CD_ARCHIVE": "请核对归档有效期、归档身份与校验值",
    "CD_IMAGE": "镜像缺件、权限不足或镜像身份不一致，禁止重建覆盖",
    "CD_RECORD": "请核对标签、附件与版本登记状态",
    "CD_SCHEMA": "不支持的历史配置或清单格式",
    "CD_PROOF": "来源证明缺失或与受信任的工作流、分支、提交不匹配",
    "CD_API": "外部命令超时，请检查服务状态",
}


def code(error, default):
    if isinstance(error, TimeoutError):
        return "CD_TIMEOUT"
    if isinstance(error, subprocess.TimeoutExpired):
        return "CD_API"
    if type(error) is ValueError and error.args and isinstance(error.args[0], str) and error.args[0] in MESSAGES:
        return error.args[0]
    return default


@contextmanager
def stage(default):
    try:
        yield
    except Exception as error:
        raise ValueError(code(error, default)) from None


def fail(error, default):
    key = code(error, default)
    message = f"BLOCKED [{key}] {MESSAGES[key]}"
    print("::error::" + message)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as out:
            print(message, file=out)
    raise SystemExit(1)
