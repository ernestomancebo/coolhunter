"""The same tool is pinned in several files; these tests fail when the pins disagree.

Dependabot bumps one file at a time, so a bump that is not followed in the others
fails here instead of leaving CI, the images and the devcontainer on different versions.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / ".github" / "workflows" / "ci.yml"
EVALS = ROOT / ".github" / "workflows" / "evals.yml"
API_DOCKERFILE = ROOT / "packages" / "api" / "Dockerfile"
SHOPPER_DOCKERFILE = ROOT / "packages" / "api" / "shopper.Dockerfile"
DEVCONTAINER_DOCKERFILE = ROOT / ".devcontainer" / "Dockerfile"
DEVCONTAINER_JSON = ROOT / ".devcontainer" / "devcontainer.json"
DEVCONTAINER_COMPOSE = ROOT / ".devcontainer" / "compose.yaml"


def _one(pattern: str, path: Path) -> str:
    found = re.findall(pattern, path.read_text(), flags=re.MULTILINE)
    assert len(found) == 1, (
        f"{path.relative_to(ROOT)}: expected one match of {pattern!r}, got {found}"
    )
    return found[0]


def test_uv_version_is_the_same_everywhere():
    versions = {
        "ci.yml": _one(r"^\s*UV_VERSION:\s*\"?([\w.\-]+)\"?\s*$", CI),
        "evals.yml": _one(r"^\s*UV_VERSION:\s*\"?([\w.\-]+)\"?\s*$", EVALS),
        "api Dockerfile": _one(r"ghcr\.io/astral-sh/uv:([\w.\-]+)", API_DOCKERFILE),
        "shopper.Dockerfile": _one(
            r"ghcr\.io/astral-sh/uv:([\w.\-]+)", SHOPPER_DOCKERFILE
        ),
        "devcontainer Dockerfile": _one(
            r"ghcr\.io/astral-sh/uv:([\w.\-]+)", DEVCONTAINER_DOCKERFILE
        ),
    }
    assert len(set(versions.values())) == 1, versions


def test_the_api_image_takes_uv_by_digest_never_latest():
    pinned = _one(
        r"(ghcr\.io/astral-sh/uv:[\w.\-]+@sha256:[0-9a-f]{64})", API_DOCKERFILE
    )
    assert ":latest" not in pinned


def test_node_version_is_the_same_in_ci_and_the_devcontainer():
    ci = _one(r"^\s*NODE_VERSION:\s*\"?([\w.\-]+)\"?\s*$", CI)
    features = json.loads(DEVCONTAINER_JSON.read_text())["features"]
    feature = next(v for k, v in features.items() if "/features/node" in k)
    assert ci == str(feature["version"]), {
        "ci.yml": ci,
        "devcontainer.json": feature["version"],
    }


def test_postgres_image_is_the_same_in_ci_and_the_devcontainer():
    ci = _one(r"^\s*image:\s*(postgres:[\w.\-]+)\s*$", CI)
    devcontainer = _one(r"^\s*image:\s*(postgres:[\w.\-]+)\s*$", DEVCONTAINER_COMPOSE)
    assert ci == devcontainer, {"ci.yml": ci, "devcontainer compose.yaml": devcontainer}
