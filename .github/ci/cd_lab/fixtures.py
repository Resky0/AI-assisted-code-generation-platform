from pathlib import Path
from tempfile import mkdtemp
from uuid import uuid4
from _cd import ROOT
from cd.records import require


class Clock:
    def __init__(self):
        self.seconds = 0

    def now(self):
        return self.seconds

    def sleep(self, seconds):
        self.seconds += seconds


class Lab:
    """No network clients. Every simulated volume is new and owned by this instance."""
    def __init__(self, parent, **options):
        require(options.keys() <= {"host", "profile"})
        require(options.get("host", "127.0.0.1") == "127.0.0.1")
        require(options.get("profile", "isolated") == "isolated")
        self.host, self.reviewer, self.user = "127.0.0.1", "test-reviewer", "test-user"
        self.clock = Clock()
        self.versions = [c * 40 for c in "abc"]
        self.id = uuid4().hex
        self.base = Path(mkdtemp(prefix=self.id, dir=parent)).resolve()
        self.owned = {}
        for name in ("mysql_data", "redis_data", "code_output", "code_deploy"):
            path = self.base / name
            path.mkdir()
            self.owned[path] = path.stat()
        self.volumes = list(self.owned)

    def clean(self, paths):
        require(set(paths) == set(self.owned))
        for path in paths:
            require(path.resolve() == path and self.owned[path].st_ino == path.stat().st_ino)
            require(not any(path.iterdir()))
        for path in paths:
            path.rmdir()
        self.base.rmdir()
