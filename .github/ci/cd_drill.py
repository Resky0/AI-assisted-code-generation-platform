"""Isolated drill commands. Incomplete scenarios never satisfy a full report."""
import argparse
import json
import re
from importlib import import_module

from _cd import ROOT
from cd.redaction import summary
from cd_lab.fixtures import Lab

CASES = tuple(f"T0{i}" for i in range(1, 9))


def execute(root, command, case):
    selected = CASES if case == "all" else [case]
    if not set(selected) <= set(CASES):
        return 2
    pointer = root / "current"
    if command == "prepare":
        root.mkdir(parents=True, exist_ok=True)
        lab = Lab(root)
        lab.clean(lab.volumes)
        (root / lab.id).mkdir()
        pointer.write_text(lab.id)
        print(lab.id)
        return 0
    if not pointer.is_file():
        return 2
    run = pointer.read_text()
    if not re.fullmatch("[0-9a-f]{32}", run):
        return 2
    folder = root / run
    if folder.is_symlink() or not folder.is_dir():
        return 2
    codes = []
    for name in selected:
        file = folder / (name + ".json")
        if command == "run":
            if file.exists():
                return 2
            lab = Lab(folder)
            try:
                try:
                    metrics = import_module("cd_lab." + name.lower()).run(lab)
                finally:
                    lab.clean(lab.volumes)
                row = summary(run, name, "PASS", metrics)
            except ModuleNotFoundError:
                row = summary(run, name, "UNAVAILABLE")
            except Exception:
                row = summary(run, name, "FAIL")
            with file.open("x") as out:
                json.dump(row, out)
        if not file.is_file():
            codes.append(2)
            print(name, "MISSING")
            continue
        row = json.loads(file.read_text())
        safe = summary(run, name, row["status"], row["metrics"])
        if row["run"] != run or row["case"] != name:
            return 2
        print(run, name, safe["status"], safe["metrics"])
        codes.append({"PASS": 0, "FAIL": 1, "UNAVAILABLE": 2}[safe["status"]])
    return 1 if 1 in codes else max(codes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("prepare", "run", "report"))
    parser.add_argument("--profile", required=True, choices=("isolated",))
    parser.add_argument("--case", choices=("all", *CASES), default="all")
    args = parser.parse_args()
    try:
        raise SystemExit(execute(ROOT / "target/cd-lab", args.command, args.case))
    except Exception:
        raise SystemExit(2)
