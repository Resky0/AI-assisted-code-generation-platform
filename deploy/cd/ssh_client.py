"""Pinned SSH client for structured submit/status delivery (T028).

Host keys are pinned out-of-band in known_hosts. No interactive shell, no agent or port
forwarding, no remote command arguments. Temporary private keys live in a mode-0700
directory and are overwritten and unlinked even when execution fails.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

from . import jcs
from .records import require

COMMANDS = ("submit", "status")
MAX_BYTES = 65536
_USER = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
_HOST = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}")
_FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{43}=?")
_KEY_TYPES = {"ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521", "ssh-rsa"}


def fingerprint(key_b64):
    raw = base64.b64decode(key_b64.encode("ascii"), validate=True)
    digest = base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii").rstrip("=")
    return "SHA256:" + digest


def validate_known_hosts(known_hosts_text, host, expected_fingerprint):
    """Refuse wildcards, malformed lines or any host fingerprint mismatch before touching keys."""
    require(type(known_hosts_text) is str and known_hosts_text.strip(), "known_hosts missing")
    require(type(host) is str and _HOST.fullmatch(host), "invalid host")
    require(type(expected_fingerprint) is str and _FINGERPRINT.fullmatch(expected_fingerprint),
            "invalid host fingerprint")
    expected = expected_fingerprint.rstrip("=")
    matched = False
    for raw_line in known_hosts_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        require(not line.startswith("@"), "cert or revoked known_hosts line refused")
        parts = line.split()
        require(len(parts) >= 3, "malformed known_hosts line")
        hosts, key_type, key_b64 = parts[0], parts[1], parts[2]
        require("*" not in hosts and "?" not in hosts and "!" not in hosts, "wildcard known_hosts refused")
        require(key_type in _KEY_TYPES, "unsupported host key type")
        if host in hosts.split(","):
            require(fingerprint(key_b64) == expected, "unknown host fingerprint")
            matched = True
    require(matched, "unknown host fingerprint")
    return True


def encode_payload(command, payload):
    require(command in COMMANDS, "unsupported ssh command")
    require(type(payload) is dict and payload, "empty ssh payload")
    raw = jcs.canonical({"command": command, "payload": payload})
    require(len(raw) <= MAX_BYTES, "ssh payload exceeds limit")
    return raw


def build_ssh_args(user, host, key_path, known_hosts_path, port=22):
    """Non-interactive, forwarding-disabled ssh command with no arbitrary remote command."""
    require(type(user) is str and _USER.fullmatch(user), "invalid ssh user")
    require(type(host) is str and _HOST.fullmatch(host), "invalid ssh host")
    require(type(port) is int and 1 <= port <= 65535, "invalid ssh port")
    return [
        "ssh",
        "-T",
        "-x",
        "-a",
        "-p", str(port),
        "-i", str(key_path),
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=yes",
        "-o", f"UserKnownHostsFile={known_hosts_path}",
        "-o", "GlobalKnownHostsFile=/dev/null",
        "-o", "IdentitiesOnly=yes",
        "-o", "ForwardAgent=no",
        "-o", "ForwardX11=no",
        "-o", "ClearAllForwardings=yes",
        "-o", "PermitLocalCommand=no",
        "-o", "RequestTTY=no",
        "-o", "ConnectTimeout=15",
        "--",
        f"{user}@{host}",
    ]


def _wipe(path):
    if path.is_file():
        try:
            size = path.stat().st_size
            with path.open("r+b") as handle:
                handle.write(b"\x00" * size)
                handle.flush()
                os.fsync(handle.fileno())
        except OSError:
            pass
        try:
            path.unlink()
        except OSError:
            pass


def _default_runner(args, payload, timeout):
    return subprocess.run(args, input=payload, capture_output=True, timeout=timeout, check=False)


def send(*, user, host, port=22, private_key, known_hosts, expected_fingerprint, command, payload,
         timeout=30, runner=None, temp_root=None):
    """Verify host fingerprint, send one structured JSON request and always wipe the temp key."""
    validate_known_hosts(known_hosts, host, expected_fingerprint)
    require(type(private_key) is str and private_key.strip(), "private key missing")
    raw = encode_payload(command, payload)
    run = runner or _default_runner
    workdir = Path(tempfile.mkdtemp(prefix="cd-ssh-", dir=temp_root))
    key_file = workdir / "id_deploy"
    hosts_file = workdir / "known_hosts"
    try:
        try:
            os.chmod(workdir, stat.S_IRWXU)
        except OSError:
            pass
        key_file.write_text(private_key, encoding="utf-8")
        hosts_file.write_text(known_hosts, encoding="utf-8")
        for file in (key_file, hosts_file):
            try:
                os.chmod(file, stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                pass
        args = build_ssh_args(user, host, key_file, hosts_file, port=port)
        result = run(args, raw, timeout)
    finally:
        _wipe(key_file)
        _wipe(hosts_file)
        shutil.rmtree(workdir, ignore_errors=True)
    require(result.returncode == 0, "ssh transport failed")
    require(type(result.stdout) is bytes and 0 < len(result.stdout) <= MAX_BYTES, "invalid ssh response")
    return jcs.loads(result.stdout)
