import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOCKERFILE = ROOT / "packages" / "api" / "Dockerfile"
DOCKERIGNORE = ROOT / ".dockerignore"

REQUIRED_IGNORES = [
    ".git",
    ".env",
    ".venv",
    "runs",
    "data",
    "ml/datasets",
    "*.pt",
    ".superpowers",
    ".beads",
    "docs",
    "tests",
    "packages/*/tests",
    "**/__pycache__",
    "weights",
]


def _stages(text: str) -> dict[str, list[str]]:
    stages: dict[str, list[str]] = {}
    current: list[str] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        match = re.match(r"FROM\s+\S+\s+AS\s+(\S+)", line, re.IGNORECASE)
        if match:
            current = stages.setdefault(match.group(1), [])
        elif current is not None and line and not line.startswith("#"):
            current.append(line)
    return stages


def test_dockerignore_lists_the_excluded_paths():
    entries = {
        line.strip().rstrip("/")
        for line in DOCKERIGNORE.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    }
    missing = [item for item in REQUIRED_IGNORES if item not in entries]
    assert missing == []


def test_dockerfile_has_build_and_prod_stages():
    assert list(_stages(DOCKERFILE.read_text())) == ["build", "prod"]


def test_prod_runs_as_app_user_before_cmd():
    prod = _stages(DOCKERFILE.read_text())["prod"]
    user = next(i for i, line in enumerate(prod) if line.startswith("USER app"))
    cmd = next(i for i, line in enumerate(prod) if line.startswith("CMD"))
    assert user < cmd


def test_prod_copies_no_secret_weight_or_data():
    prod = _stages(DOCKERFILE.read_text())["prod"]
    copies = [line for line in prod if line.upper().startswith(("COPY", "ADD"))]
    assert copies
    for line in copies:
        assert not re.search(r"\.env|\.pt\b|\bruns\b|\bml\b|\bdata\b", line), line


def test_no_secret_named_arg_or_env():
    for line in DOCKERFILE.read_text().splitlines():
        if re.match(r"\s*(ARG|ENV)\b", line, re.IGNORECASE):
            assert not re.search(r"KEY|SECRET|TOKEN|PASSWORD", line.upper()), line


def test_never_preloads():
    assert "--preload" not in DOCKERFILE.read_text()
