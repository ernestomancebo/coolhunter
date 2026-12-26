"""Static checks of the shopper image (packages/api/shopper.Dockerfile).

The real build and run are checked by hand (docker build, then /healthz on the
running container); these keep the file's promises from drifting.
"""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOCKERFILE = ROOT / "packages" / "api" / "shopper.Dockerfile"
DOCKERIGNORE = ROOT / "packages" / "api" / "shopper.Dockerfile.dockerignore"
LOCK = ROOT / "uv.lock"

# The matcher's models: coolhunter-core imports them lazily and the shopper never does.
SKIPPED_ROOTS = {
    "faiss-cpu",
    "open-clip-torch",
    "timm",
    "torch",
    "torchvision",
    "transformers",
    "ultralytics",
}


def _instructions(text: str) -> list[str]:
    """Logical lines: comments dropped, backslash continuations joined."""
    lines: list[str] = []
    pending = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not pending and (not line or line.startswith("#")):
            continue
        if line.endswith("\\"):
            pending += line[:-1] + " "
            continue
        lines.append(pending + line)
        pending = ""
    if pending:
        lines.append(pending)
    return lines


def _stages() -> dict[str, list[str]]:
    stages: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in _instructions(DOCKERFILE.read_text()):
        match = re.match(r"FROM\s+\S+\s+AS\s+(\S+)", line, re.IGNORECASE)
        if match:
            current = stages.setdefault(match.group(1), [])
        elif current is not None:
            current.append(line)
    return stages


def _env(stage: list[str]) -> dict[str, str]:
    env: dict[str, str] = {}
    for line in stage:
        if line.startswith("ENV "):
            for name, value in re.findall(r'(\w+)=("[^"]*"|\S+)', line[4:]):
                env[name] = value.strip('"')
    return env


def _one(stage: list[str], prefix: str) -> str:
    found = [line for line in stage if line.startswith(prefix)]
    assert len(found) == 1, found
    return found[0]


def test_froms_are_two_slim_python_stages():
    froms = [
        line
        for line in _instructions(DOCKERFILE.read_text())
        if line.upper().startswith("FROM")
    ]
    assert froms == [
        "FROM python:3.14-slim AS build",
        "FROM python:3.14-slim AS prod",
    ]


def test_uv_comes_from_a_pinned_release():
    build = _stages()["build"]
    copy = _one(build, "COPY --from=ghcr.io/astral-sh/uv")
    assert re.match(r"COPY --from=ghcr\.io/astral-sh/uv:\d+\.\d+\.\d+ ", copy), copy


def test_the_build_installs_the_api_from_the_lock_without_dev_or_editable():
    syncs = [line for line in _stages()["build"] if "uv sync" in line]
    assert syncs
    for line in syncs:
        for flag in (
            "--locked",
            "--no-dev",
            "--package coolhunter-api",
            "--no-editable",
        ):
            assert flag in line, (flag, line)


def test_the_skipped_packages_are_exactly_those_only_the_matcher_models_need():
    lock = {
        package["name"]: package
        for package in tomllib.loads(LOCK.read_text())["package"]
    }

    def edges(name: str, extras: tuple[str, ...]) -> list[tuple[str, tuple[str, ...]]]:
        package = lock[name]
        deps = list(package.get("dependencies", []))
        for extra in extras:
            deps += package.get("optional-dependencies", {}).get(extra, [])
        return [(dep["name"], tuple(dep.get("extra", []))) for dep in deps]

    def reachable(pruned: set[str]) -> set[str]:
        seen: set[tuple[str, tuple[str, ...]]] = set()
        stack = [("coolhunter-api", ())]
        while stack:
            node = stack.pop()
            if node[0] in pruned or node in seen:
                continue
            seen.add(node)
            stack.extend(edges(*node))
        return {name for name, _ in seen}

    expected = reachable(set()) - reachable(SKIPPED_ROOTS)
    skip = _one(_stages()["build"], "ARG SKIP=")
    assert set(re.findall(r"--no-install-package (\S+?)(?=[\s\"])", skip)) == expected
    assert all("$SKIP" in line for line in _stages()["build"] if "uv sync" in line)


def test_the_build_fetches_the_models_where_the_image_reads_them():
    from coolhunter_api.infrastructure.mediapipe_models import (
        FACE_LANDMARKER,
        GARMENT_CUTOUT,
        SELFIE_SEGMENTER,
    )

    build, prod = _stages()["build"], _stages()["prod"]
    fetch = [line for line in build if line.startswith("RUN ")]
    assert fetch[-1].endswith("python -m coolhunter_api.entrypoints.fetch_models")
    paths = {
        "COOLHUNTER_SELFIE_SEGMENTER_WEIGHTS": f"mediapipe/{SELFIE_SEGMENTER.name}",
        "COOLHUNTER_FACE_LANDMARKER_WEIGHTS": f"mediapipe/{FACE_LANDMARKER.name}",
        "COOLHUNTER_GARMENT_CUTOUT_WEIGHTS": f"cutout/{GARMENT_CUTOUT.name}",
    }
    for name, file in paths.items():
        assert _env(build)[name] == _env(prod)[name]
        assert _env(prod)[name] == f"/app/weights/{file}"
    assert "COPY --from=build /app/weights/mediapipe /app/weights/mediapipe" in prod
    assert "COPY --from=build /app/weights/cutout /app/weights/cutout" in prod


def test_prod_points_the_migrate_entrypoint_at_the_copied_migrations():
    prod = _stages()["prod"]
    assert "COPY packages/api/migrations /app/migrations" in prod
    assert _env(prod)["COOLHUNTER_MIGRATIONS_DIR"] == "/app/migrations"


def test_prod_copies_only_the_venv_models_and_migrations():
    copies = [
        line for line in _stages()["prod"] if line.upper().startswith(("COPY", "ADD"))
    ]
    assert copies == [
        "COPY --from=build /app/.venv /app/.venv",
        "COPY --from=build /app/weights/mediapipe /app/weights/mediapipe",
        "COPY --from=build /app/weights/cutout /app/weights/cutout",
        "COPY packages/api/migrations /app/migrations",
    ]


def test_no_copy_brings_secrets_datasets_or_matcher_weights():
    for line in _instructions(DOCKERFILE.read_text()):
        if line.upper().startswith(("COPY", "ADD")):
            assert not re.search(
                r"\.env|\.pt\b|\bml\b|\bruns\b|\bdata\b|yolo|segmenter\.pt", line
            ), line


def test_no_secret_named_arg_or_env():
    for line in _instructions(DOCKERFILE.read_text()):
        if re.match(r"(ARG|ENV)\b", line, re.IGNORECASE):
            names = re.findall(r"(\w+)=", line[4:]) or [line[4:].strip()]
            for name in names:
                assert not re.search(r"KEY|SECRET|TOKEN|PASSWORD", name.upper()), name


def test_prod_runs_as_a_non_root_user_before_cmd():
    prod = _stages()["prod"]
    assert any("useradd" in line and "--uid 10001" in line for line in prod)
    user = next(i for i, line in enumerate(prod) if line == "USER app")
    cmd = next(i for i, line in enumerate(prod) if line.startswith("CMD"))
    assert user < cmd


def test_cmd_migrates_then_serves_the_shopper_on_port():
    cmd = _one(_stages()["prod"], "CMD ").replace("\\", "")  # exec form escapes quotes
    migrate = cmd.index("python -m coolhunter_api.entrypoints.migrate || exit 1")
    serve = cmd.index("exec uvicorn coolhunter_api.entrypoints.shopper_main:app")
    assert migrate < serve
    # Staging and production migrate in CI before they deploy (ADR 0012, 0014) and
    # set COOLHUNTER_MIGRATE_ON_START=false to skip a slow start; the default keeps
    # previews, local runs and compose migrating before they serve.
    assert 'COOLHUNTER_MIGRATE_ON_START:-true}" != "false"' in cmd
    assert cmd.index("COOLHUNTER_MIGRATE_ON_START") < migrate
    assert "--host 0.0.0.0" in cmd
    assert "--port ${PORT:-8000}" in cmd
    assert "--proxy-headers" in cmd


def test_healthcheck_hits_healthz_on_port():
    check = _one(_stages()["prod"], "HEALTHCHECK ")
    assert "/healthz" in check
    assert "PORT" in check


def test_the_context_is_an_allow_list_without_secrets_or_datasets():
    entries = [
        line.strip()
        for line in DOCKERIGNORE.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert entries[0] == "*"
    allowed = [entry[1:] for entry in entries if entry.startswith("!")]
    assert allowed
    for entry in allowed:
        assert not re.search(r"\.env|\bml\b|weights|\bdata\b|\.pt\b", entry), entry


def test_the_build_swaps_in_the_headless_opencv_at_the_locked_version():
    swap = _one(_stages()["build"], 'RUN v="$(uv pip freeze')
    assert "uv pip uninstall --python /app/.venv/bin/python opencv-python" in swap
    assert 'opencv-python-headless==$v"' in swap
    assert "--no-deps" in swap


def test_the_build_leaves_tests_and_type_stubs_out_of_the_venv():
    swap = _one(_stages()["build"], 'RUN v="$(uv pip freeze')
    assert "-name tests -o -name test" in swap
    assert "-name '*.pyi' -delete" in swap


def test_prod_installs_the_gl_loaders_without_mesa():
    apt = _one(_stages()["prod"], "RUN apt-get update")
    installed = apt.split("apt-get install", 1)[1].split("&&", 1)[0]
    # libgl1 and libegl1 (through apt) both pull in Mesa and LLVM
    for package in ("libgl1", "libegl1", "libgles2", "libxcb1"):
        assert package not in installed, package
    assert "apt-get download libglvnd0 libegl1 libgles2" in apt
    assert "dpkg -i --force-depends" in apt


def test_cmd_records_the_boot_time_before_anything_else_runs():
    cmd = _one(_stages()["prod"], "CMD ").replace("\\", "")
    stamp = cmd.index("export COOLHUNTER_BOOT_EPOCH=$(date +%s.%N);")
    assert stamp < cmd.index("COOLHUNTER_MIGRATE_ON_START")
    assert stamp < cmd.index("python -m coolhunter_api.entrypoints.migrate")
    assert stamp < cmd.index("exec uvicorn")
