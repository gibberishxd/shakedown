"""docker-compose.prod.yml hands each app the settings it reads (docs/DEPLOY.md).

Compose gives a container only the variables the file names. A setting the file forgets is
ignored without a word, however it is set in .env.prod: sign-in and the Claude key were missing
that way. These tests compare the file with the code, so the next new setting can't be forgotten.
"""

import re

import pytest
import yaml

from worker.config import REPO_ROOT, Settings

# ${NAME}, ${NAME:-default} or ${NAME:?error}
VARIABLE = re.compile(r"\$\{(\w+)(?::([-?])([^}]*))?\}")

# Settings that deliberately don't reach a container, and why.
WORKER_LEFT_OUT = {
    "DATABASE_URL": "the admin connection: only the migrate job gets it",
    "DATA_DIR": "local disk storage; production uses the object store",
    "CLAUDE_CLI_MODEL": "claude-cli is for the owner's local testing",
    "CLAUDE_CLI_CHEAP_MODEL": "claude-cli is for the owner's local testing",
    "JUDGE_PROVIDER": "benchmark",
    "JUDGE_MODEL": "benchmark",
    "BENCH_MAX_COST_USD": "benchmark",
    "DEMO2_URL": "benchmark",
    "CLEAN_DEMO2_URL": "benchmark",
    "LOCAL_APP_URLS": "benchmark",
    "FAKE_SCRIPT": "tests",
    "DEEP_SCRIPT": "tests",
}
WEB_LEFT_OUT = {
    "DATABASE_URL": "the admin connection: only the migrate job gets it",
    "DATA_DIR": "local disk storage; production uses the object store",
    "NODE_ENV": "set by the image",
    "NEXT_RUNTIME": "set by Next.js",
}
# Set by the file itself, whatever .env.prod says.
FIXED = {
    "STORAGE": "s3",
    "LOG_FORMAT": "json",
    "DEEP_AUTH": "api",  # never this machine's Claude login
}
# Built from other variables: the app roles' passwords and the public address.
BUILT = {"WEB_DATABASE_URL", "WORKER_DATABASE_URL", "NEXTAUTH_URL"}
# Where the production stack's own default differs from the worker's.
STACK_DEFAULTS = {
    "LLM_PROVIDER": "ollama",
    "OLLAMA_URL": "http://host.docker.internal:11434",
    "OLLAMA_MODEL": "gemma4:12b",
    "S3_ENDPOINT": "http://objectstore:9000",
    "DEMO_URL": "",
    "CLEAN_DEMO_URL": "",
}


def compose_environment(service: str) -> dict[str, str]:
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.prod.yml").read_text())
    return {k: str(v) for k, v in compose["services"][service]["environment"].items()}


def container_environment(service: str, env_prod: dict[str, str]) -> dict[str, str]:
    """What the service's container gets with these lines in .env.prod."""

    def value(match: re.Match) -> str:
        name, kind, rest = match.groups()
        return env_prod.get(name) or (rest if kind == "-" else "")

    return {k: VARIABLE.sub(value, v) for k, v in compose_environment(service).items()}


def worker_settings() -> set[str]:
    return {name.upper() for name in Settings.model_fields}


def web_settings() -> set[str]:
    """Every environment variable the web app's own code reads."""
    web = REPO_ROOT / "apps" / "web"
    files = [web / "instrumentation.ts"]
    for folder in ("app", "components", "lib"):
        files += [p for p in (web / folder).rglob("*.ts*") if ".test." not in p.name]
    return {n for f in files for n in re.findall(r"\benv\.([A-Z][A-Z0-9_]+)", f.read_text())}


def test_the_worker_gets_every_setting_it_reads():
    passed = set(compose_environment("worker"))
    assert worker_settings() - passed == set(WORKER_LEFT_OUT)


def test_the_web_app_gets_every_setting_it_reads():
    read = web_settings()
    assert {"AUTH_GITHUB_ID", "TRUST_PROXY", "S3_BUCKET"} <= read  # the search itself works
    assert read - set(compose_environment("web")) == set(WEB_LEFT_OUT)


@pytest.mark.parametrize("service", ["web", "worker"])
def test_a_line_in_env_prod_arrives_under_the_same_name(service):
    names = set(compose_environment(service)) - set(FIXED) - BUILT
    got = container_environment(service, {name: f"my-{name}" for name in names})
    assert {n: got[n] for n in names} == {n: f"my-{n}" for n in names}


def test_what_the_file_sets_itself_cannot_be_changed_by_env_prod():
    got = container_environment("worker", {name: "other" for name in FIXED})
    assert {n: got.get(n) for n in FIXED} == FIXED


def test_blank_lines_give_the_worker_its_own_defaults():
    # A copy of .env.example has blank lines, and a blank number stops the worker from starting.
    got = container_environment("worker", {})
    fields = {n: got[n] for n in worker_settings() & set(got) if n not in BUILT | set(FIXED)}
    settings = Settings(_env_file=None, **{n.lower(): v for n, v in fields.items()})
    for name in fields:
        default = Settings.model_fields[name.lower()].default
        expected = STACK_DEFAULTS.get(name, default)
        assert getattr(settings, name.lower()) == expected, name


def test_secrets_reach_only_the_app_that_uses_them():
    web, worker = compose_environment("web"), compose_environment("worker")
    assert not {"ANTHROPIC_API_KEY", "OPENAI_COMPAT_API_KEY", "WORKER_DATABASE_URL"} & set(web)
    assert not {"AUTH_GITHUB_SECRET", "EMAIL_SERVER", "WEB_DATABASE_URL"} & set(worker)
    for environment in (web, worker):  # the database's admin password: only the migrate job
        assert "PROD_DB_PASSWORD" not in " ".join(environment.values())
