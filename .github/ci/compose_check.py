"""Run a fresh four-service stack without any developer or production credentials."""
import os
from pathlib import Path
import secrets
import subprocess

ROOT = Path(__file__).resolve().parents[2]
NAME = "ci-" + secrets.token_hex(8)
ENV = {k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "MYSQL_", "AI_", "COS_"))}
ENV.update(MYSQL_ROOT_PASSWORD=secrets.token_hex(24), MYSQL_PASSWORD=secrets.token_hex(24),
           REDIS_PASSWORD=secrets.token_hex(24), AI_API_KEY="mock", WEB_BIND="127.0.0.1",
           WEB_PORT="18080", COMPOSE_DISABLE_ENV_FILE="1")


def compose(*args, data=None):
    subprocess.run(["docker", "compose", "-p", NAME, "-f", "compose.yaml",
                    "-f", ".github/ci/isolated.yaml", *args],
                   cwd=ROOT, env=ENV, check=True, input=data, text=True)


def main():
    compose("config", "--quiet")
    try:
        compose("up", "--build", "--detach", "--wait", "--wait-timeout", "180")
        compose("exec", "-T", "mysql", "sh", "-ec",
                'MYSQL_PWD="$MYSQL_PASSWORD" mysql -h127.0.0.1 -uapp -D yu_ai_code_mother '
                '-e "SELECT 1 FROM app LIMIT 1; SELECT 1 FROM ai_model_usage LIMIT 1;"')
        compose("exec", "-T", "redis", "sh", "-ec",
                'test "$(redis-cli SET ci:probe ok EX 30)" = OK && test "$(redis-cli GET ci:probe)" = ok')
        compose("exec", "-T", "backend", "node", "-", data=Path(__file__).with_name("probe.cjs").read_text())
    except subprocess.CalledProcessError:
        compose("ps", "--all")
        raise
    finally:
        compose("down", "--volumes", "--remove-orphans")


if __name__ == "__main__":
    main()
