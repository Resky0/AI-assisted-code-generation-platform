"""Compile ContainerSmoke against the original boot jar, with no Maven rebuild."""
import os
import re
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from _cd import ROOT
from artifacts import docker, docker_command, local
from cd.evidence import SMOKE
from cd.records import require


def configure(backend, fixture):
    backend["environment"]["P0_SMOKE"] = "isolated"
    backend["environment"]["NPM_CONFIG_OFFLINE"] = "true"
    backend["volumes"].append(dict(type="bind", source=fixture.as_posix(), target="/fixture", read_only=True))
    backend["entrypoint"] = [
        "java", "-Dloader.path=/fixture", "-Dloader.main=com.resky.yuaicodemother.generation.ContainerSmoke",
        "-cp", "/app/app.jar", "org.springframework.boot.loader.launch.PropertiesLauncher"]
    backend["healthcheck"] = {"disable": True}


def compile_fixture(image, tmp):
    jar = tmp / "app.jar"
    cid = docker("create", "--network", "none", image)
    try:
        docker("cp", cid + ":/app/app.jar", str(jar))
    finally:
        docker("rm", cid)
    with ZipFile(jar) as archive:
        for entry in archive.namelist():
            if entry.startswith(("BOOT-INF/lib/", "BOOT-INF/classes/")):
                archive.extract(entry, tmp)
    out = tmp / "fixture"
    out.mkdir()
    source = ROOT / "src/it/java/com/resky/yuaicodemother/generation/ContainerSmoke.java"
    cp = os.pathsep.join([str(tmp/"BOOT-INF/classes"), str(tmp/"BOOT-INF/lib/*")])
    subprocess.run(["javac", "--release", "21", "-encoding", "UTF-8", "-proc:none", "-cp", cp,
                    "-d", str(out), str(source)], check=True)
    return out


def smoke(src, images, stack_type):
    with TemporaryDirectory() as base:
        tmp = Path(base)
        fixture = compile_fixture(local("backend", src), tmp)
        with stack_type(tmp, src, fixture) as stack:
            opts = ["--no-build", "--pull", "never", "--no-deps"]
            stack.call("up", *opts, "-d", "--wait", "--wait-timeout", "180", "mysql", "redis", "frontend")
            stack.call("up", *opts, "-d", "backend")
            for s in ("backend", "frontend"):
                require(stack.actual(s) == images[s]["imageId"])
            cid = stack.call("ps", "-aq", "backend")
            result = subprocess.run(docker_command("wait", cid), capture_output=True, text=True,
                                    timeout=300, check=True)
            output = subprocess.run(docker_command("logs", cid), stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", check=True)
            logs = output.stdout.splitlines()
            if result.stdout.strip() != "0":
                lines = re.findall(r"ContainerSmoke\.java:(\d{1,5})\)", output.stdout)
                print("Fixture failed at ContainerSmoke.java lines", ",".join(lines[-4:]) or "unknown")
                raise ValueError("fixture failed")
            for kind in ("html", "vue_project"):
                require(logs.count("PASS generation, publish and cover writeback " + kind) == 1,
                        "joint probe failed: " + kind)
    print("PASS HTML + Vue stream, tool, build, preview, publication and cover")
    return dict.fromkeys(SMOKE, True)
