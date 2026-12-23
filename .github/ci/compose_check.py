"""Run only random, loopback-free test stacks. Never remove resources by project name alone."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
from tempfile import TemporaryDirectory

from _cd import ROOT
from artifacts import api, artifacts, docker, docker_command, inspect, load_pair, local, pin_engine, source
from cd.evidence import evidence, SERVICES
from cd.records import require
from cd.release import encode

VOLUMES = {"mysql_data", "redis_data", "code_output", "code_deploy"}
PROJECT = "com.docker.compose.project"


def check_ownership(run, labels, project):
    require(project == "ci-" + run and labels.get("ci.run") == run and
            labels.get(PROJECT) == project, "foreign resource: cleanup refused")


def local_engine():
    require(not any(os.getenv(k) for k in ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG",
                                            "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "BUILDX_BUILDER",
                                            "BUILDKIT_HOST")), "custom engine refused")
    endpoint = subprocess.check_output(
        ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
        text=True, stderr=subprocess.DEVNULL, timeout=15).strip()
    require(endpoint in {"unix:///var/run/docker.sock", "npipe:////./pipe/docker_engine",
                         "npipe:////./pipe/dockerDesktopLinuxEngine"}, "nonlocal engine")
    pin_engine(endpoint)
    identity = docker("info", "--format", "{{.ID}}")
    require(identity and identity != "<no value>", "missing Docker identity")
    return identity


def ensure_dependencies():
    for image in ("mysql:8.4", "redis:7-alpine"):
        try:
            docker("image", "inspect", image)
        except subprocess.CalledProcessError:
            docker("pull", image)


class Stack:
    def __init__(self, tmp, src=None, fixture=None):
        self.run = secrets.token_hex(12)
        self.name = "ci-" + self.run
        self.engine = local_engine()
        self.created = set()
        self.env = {k: v for k, v in os.environ.items() if k in
                    ("PATH", "Path", "HOME", "USERPROFILE", "SYSTEMROOT", "SystemRoot", "TEMP", "TMP")}
        self.env.update(MYSQL_ROOT_PASSWORD=secrets.token_hex(24), MYSQL_PASSWORD=secrets.token_hex(24),
                        REDIS_PASSWORD=secrets.token_hex(24), AI_API_KEY="mock", CI_RUN=self.run,
                        COMPOSE_DISABLE_ENV_FILE="1")
        self.base = ["compose", "-p", self.name, "-f", "compose.yaml",
                     "-f", ".github/ci/isolated.yaml"]
        raw = self.call("config", "--format", "json")
        model = json.loads(raw)
        require(set(model["services"]) == {"mysql", "redis", *SERVICES})
        require(set(model["volumes"]) == VOLUMES and model["networks"]["default"]["internal"])
        require(set(model["networks"]) == {"default"})
        for key, item in {**model["volumes"], **model["networks"]}.items():
            require(not item.get("external") and not item.get("driver_opts") and not item.get("driver"))
            require(item["name"] == self.name + "_" + key and item["labels"]["ci.run"] == self.run)
        require(model["networks"]["default"]["name"] == self.name + "_default")
        for service, item in model["services"].items():
            require(not item.get("ports") and set(item["networks"]) == {"default"})
            require(not item.get("privileged") and not item.get("volumes_from"))
            for mount in item["volumes"]:
                if mount["type"] == "volume":
                    require(mount["source"] in VOLUMES)
                else:
                    require(mount["type"] == "bind" and mount["read_only"])
                    require(Path(mount["source"]).resolve() in {
                        ROOT / "sql/create_sql.sql", ROOT / "deploy/application.yml",
                        ROOT / "deploy/models", ROOT / "deploy/nginx/default.conf"})
            item["restart"] = "no"
            item.setdefault("labels", {})["ci.run"] = self.run
            if src and service in SERVICES:
                item.pop("build", None)
                item.update(image=local(service, src), pull_policy="never")
        backend = model["services"]["backend"]
        models = tmp / "empty-models"
        models.mkdir()
        for mount in backend["volumes"]:
            if mount["target"] == "/app/config/models":
                mount.update(source=models.as_posix(), read_only=True)
        if fixture:
            from cd_smoke import configure
            configure(backend, fixture)
        self.spec = tmp / "lab.json"
        # Compose config already escapes literal dollars for the next parse.
        self.spec.write_text(json.dumps(model), encoding="utf-8")
        self.base = self.base[:3] + ["-f", str(self.spec)]
        self.volumes = {v["name"] for v in model["volumes"].values()}
        self.network = self.name + "_default"

    def call(self, *args, data=None, timeout=600):
        require(local_engine() == self.engine, "engine identity changed")
        env = self.env.copy()
        if args[0] == "build":
            # Docker Hub authentication may require a proxy. Never forward it to test services.
            env.update({k: v for k, v in os.environ.items()
                        if k.upper() in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY")})
        try:
            return subprocess.run(docker_command(*self.base, *args), cwd=ROOT, env=env, check=True, input=data,
                                  capture_output=True, text=True, encoding="utf-8", timeout=timeout).stdout.strip()
        finally:
            if args[0] == "up":
                self.created.update(self.inventory())

    def resources(self, kind):
        fmt = "{{.Name}}" if kind == "volume" else "{{.ID}}"
        args = ["ls", "--filter", "label=" + PROJECT + "=" + self.name, "--format", fmt]
        if kind == "container":
            args.append("--all")
        return docker(kind, *args).splitlines()

    def __enter__(self):
        require(self.volumes.isdisjoint(docker("volume", "ls", "-q").splitlines()))
        require(self.network not in docker("network", "ls", "--format", "{{.Name}}").splitlines())
        require(not any(self.resources(k) for k in ("container", "network", "volume")))
        return self

    def inventory(self):
        require(local_engine() == self.engine)
        owned = []
        for kind in ("container", "network", "volume"):
            for ref in self.resources(kind):
                row = json.loads(docker(kind, "inspect", ref))[0]
                labels = row["Config"]["Labels"] if kind == "container" else row["Labels"]
                check_ownership(self.run, labels or {}, self.name)
                if kind == "volume":
                    require(row["Name"] in self.volumes)
                if kind == "network":
                    require(row["Name"] == self.network)
                owned.append((kind, row["Name"], row["CreatedAt"]) if kind == "volume"
                             else (kind, row["Id"], row["Created"]))
        return owned

    def __exit__(self, *exception):
        owned = self.inventory()
        require(set(owned) == self.created, "resource identity changed: cleanup refused")
        for kind, ref, _ in owned:
            require(local_engine() == self.engine, "cleanup refused: engine changed")
            docker(kind, "rm", *(["-f"] if kind == "container" else []), ref)

    def actual(self, service):
        cid = self.call("ps", "-a", "-q", service)
        return docker("inspect", "--format", "{{.Image}}", cid)

    def probe(self, original):
        if not original:
            self.call("build", *SERVICES)
        self.call("up", "--no-build", "--pull", "never", "--detach", "--wait", "--wait-timeout", "180")
        self.call("exec", "-T", "mysql", "sh", "-ec",
                  'MYSQL_PWD="$MYSQL_PASSWORD" mysql -h127.0.0.1 -uapp -D yu_ai_code_mother '
                  '-e "SELECT 1 FROM app LIMIT 1; SELECT 1 FROM ai_model_usage LIMIT 1;"')
        self.call("exec", "-T", "redis", "sh", "-ec",
                  'test "$(redis-cli SET ci:probe ok EX 30)" = OK && test "$(redis-cli GET ci:probe)" = ok')
        self.call("exec", "-T", "backend", "node", "-",
                  data=Path(__file__).with_name("probe.cjs").read_text(encoding="utf-8"))
        return {s: self.actual(s) for s in SERVICES}


def integrate(src=None, images=None):
    local_engine()
    if src:
        for service in SERVICES:
            require(inspect(local(service, src), src["sourceSha"]) == images[service]["imageId"],
                    "image changed before integration")
    ensure_dependencies()
    with TemporaryDirectory() as temp, Stack(Path(temp), src) as stack:
        observed = stack.probe(bool(src))
    print("PASS isolated database, cache, login, preview and publication", flush=True)
    if src:
        from cd_smoke import smoke
        require(all(observed[s] == images[s]["imageId"] for s in SERVICES))
        return evidence(src, images, observed, smoke(src, images, Stack))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--original", action="store_true")
    args = parser.parse_args()
    local_engine()
    if not args.original:
        integrate()
        return
    src = source()
    src["workflowId"] = api("/actions/workflows/ci.yml")["id"]
    images = load_pair(src, artifacts(src))
    result = integrate(src, images)
    Path("verified.json").write_bytes(encode(result))


if __name__ == "__main__":
    main()
