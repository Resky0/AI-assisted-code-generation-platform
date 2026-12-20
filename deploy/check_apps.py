"""Read-only application file audit. Feed mysql -N -B output via stdin."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys

BUILDING = {"GENERATING", "BUILDING", "STARTING"}


def mounted(root):
    if os.path.ismount(root):
        return True
    # ismount() alone misses bind mounts backed by the same Linux filesystem.
    info = Path("/proc/self/mountinfo")
    if not info.is_file():
        return False
    expected = str(root.resolve())
    return any(line.split()[4].replace("\\040", " ") == expected
               for line in info.read_text(encoding="utf-8").splitlines())


def index(root, directory, suffix):
    folder = root / directory
    path = folder / suffix
    if any(p.is_symlink() for p in (folder, path, path.parent)):
        return "UNSAFE_PATH"
    if not path.is_file():
        return "MISSING"
    try:
        content = path.read_bytes()
    except OSError:
        return "UNREADABLE"
    if not re.search(rb"<(?:html|body|!doctype\s+html)\b", content, re.I):
        return "INVALID_HTML"
    if re.search(rb"<(?:title|h1)[^>]*>\s*(?:404|50[0234])\b", content, re.I):
        return "ERROR_PAGE"
    return hashlib.sha256(content).hexdigest()


def audit(rows, source, published, offline=False):
    for root in (source, published):
        if (not root.is_dir() or root.is_symlink() or not os.access(root, os.R_OK | os.X_OK)
                or (not offline and not mounted(root))):
            raise ValueError("MOUNT_ERROR")
    if source.samefile(published):
        raise ValueError("MOUNT_ERROR")
    for line in rows:
        app, kind, key, phase = line.rstrip("\r\n").split("\t")
        if not app.isdigit() or not re.fullmatch(r"[a-zA-Z0-9_-]*", key):
            raise ValueError("INVALID_ROW")
        if phase in BUILDING:
            yield {"id": app, "state": "BUILDING"}
            continue
        if kind not in {"html", "multi_file", "vue_project"}:
            yield {"id": app, "state": "NO_SOURCE_TYPE"}
            continue
        folder = kind + "_" + app
        preview = index(source, folder, "dist/index.html" if kind == "vue_project" else "index.html")
        live = index(published, key, "index.html") if key else None
        source_ok = (source / folder).is_dir() and not (source / folder).is_symlink()
        if kind == "vue_project":
            package = source / folder / "package.json"
            source_ok = source_ok and package.is_file() and not package.is_symlink()
        valid = source_ok and len(preview) == 64 and (live is None or len(live) == 64)
        yield {"id": app, "state": "OK" if valid else "CHECK_FILES", "source": source_ok,
               "preview": preview, "published": live}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("published", type=Path)
    parser.add_argument("--offline", action="store_true", help="audit an extracted backup without mount checks")
    parser.add_argument("--compare", type=Path, help="previous JSON audit for the same database")
    args = parser.parse_args()
    try:
        report = sorted(audit(sys.stdin, args.source, args.published, args.offline), key=lambda r: r["id"])
        if not report:
            raise ValueError("EMPTY_INPUT")
        print(json.dumps(report, indent=2))
        if args.compare and report != json.loads(args.compare.read_text(encoding="utf-8-sig")):
            print("MIGRATION_MISMATCH", file=sys.stderr)
            return 2
        return int(any(row["state"] != "OK" for row in report))
    except (OSError, ValueError) as error:
        print("MOUNT_ERROR" if str(error) == "MOUNT_ERROR" else "AUDIT_INPUT_ERROR", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
