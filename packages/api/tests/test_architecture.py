"""The layer rules hold on the real tree, and each rule breaks when a forbidden import is planted."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
API = REPO / "packages" / "api"
LAYERS = ("entrypoints", "infrastructure", "application", "domain")

LAYERS_RULE = "Layers point inward"
FRAMEWORKS_RULE = "Domain and application import no framework"
DOMAIN_LOGGING_RULE = "Domain imports no structlog"
PLATFORM_ERRORS_RULE = "Domain and application use platform only for errors"
PLATFORM_ISOLATED_RULE = "Platform depends on no layer"
CATALOG_RULE = "The API never loads the catalog index"
FAKES_RULE = "Production code never imports the fakes"
FAKER_RULE = "The fakes never import faker"

# name -> (contract the plant must break, module path, planted source)
# A module path of "testing.py" or "container.py" appends to the existing module;
# anything else is written as a new module in that package.
PLANTS = {
    "domain_imports_pydantic_settings": (
        FRAMEWORKS_RULE,
        "domain/planted.py",
        "import pydantic_settings\n",
    ),
    "domain_imports_structlog": (
        DOMAIN_LOGGING_RULE,
        "domain/planted.py",
        "import structlog\n",
    ),
    "application_imports_langgraph": (
        FRAMEWORKS_RULE,
        "application/planted.py",
        "import langgraph\n",
    ),
    "application_imports_pillow": (
        FRAMEWORKS_RULE,
        "application/planted.py",
        "import PIL\n",
    ),
    "application_imports_langchain_community": (
        FRAMEWORKS_RULE,
        "application/planted.py",
        "import langchain_community\n",
    ),
    "application_imports_infrastructure": (
        LAYERS_RULE,
        "application/planted.py",
        "from coolhunter_api import infrastructure\n",
    ),
    "application_imports_container": (
        LAYERS_RULE,
        "application/planted.py",
        "from coolhunter_api import container\n",
    ),
    "domain_imports_application": (
        LAYERS_RULE,
        "domain/planted.py",
        "from coolhunter_api import application\n",
    ),
    "domain_imports_platform_settings": (
        PLATFORM_ERRORS_RULE,
        "domain/planted.py",
        "from coolhunter_api.platform import settings\n",
    ),
    "platform_imports_domain": (
        PLATFORM_ISOLATED_RULE,
        "platform/planted.py",
        "from coolhunter_api import domain\n",
    ),
    "infrastructure_imports_core_index": (
        CATALOG_RULE,
        "infrastructure/planted.py",
        "import coolhunter_core.index\n",
    ),
    "infrastructure_imports_the_fakes": (
        FAKES_RULE,
        "infrastructure/planted.py",
        "from coolhunter_api import testing\n",
    ),
    "container_imports_the_fakes": (
        FAKES_RULE,
        "container.py",
        "from coolhunter_api import testing\n",
    ),
    "the_fakes_import_faker": (FAKER_RULE, "testing.py", "import faker\n"),
}


def _lint(cwd, pythonpath):
    executable = shutil.which("lint-imports") or str(
        Path(sys.executable).parent / "lint-imports"
    )
    env = {**os.environ, "PYTHONPATH": str(pythonpath)}
    return subprocess.run(
        [executable, "--config", "pyproject.toml"],
        check=False,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )


def test_every_layer_package_exists():
    for layer in (*LAYERS, "platform"):
        assert (API / "src" / "coolhunter_api" / layer / "__init__.py").is_file()


def test_contracts_hold_on_the_real_tree():
    result = _lint(API, API / "src")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Contracts:" in result.stdout


@pytest.fixture
def tree_copy(tmp_path):
    shutil.copytree(
        API / "src" / "coolhunter_api",
        tmp_path / "src" / "coolhunter_api",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    shutil.copy(API / "pyproject.toml", tmp_path / "pyproject.toml")
    return tmp_path


@pytest.mark.parametrize("name", PLANTS)
def test_planted_forbidden_import_breaks_its_contract(tree_copy, name):
    contract, path, source = PLANTS[name]
    src = tree_copy / "src"
    clean = _lint(tree_copy, src)
    assert clean.returncode == 0, clean.stdout + clean.stderr
    assert f"{contract} KEPT" in clean.stdout

    target = src / "coolhunter_api" / path
    if target.exists():
        target.write_text(target.read_text() + source)
    else:
        target.write_text(source)
    planted = _lint(tree_copy, src)

    assert planted.returncode != 0, planted.stdout
    assert f"{contract} BROKEN" in planted.stdout, planted.stdout


def test_application_may_log_with_structlog(tree_copy):
    # application logs through structlog by design; only the domain is kept from it
    src = tree_copy / "src"
    target = src / "coolhunter_api" / "application" / "planted.py"
    target.write_text("import structlog\n")
    planted = _lint(tree_copy, src)
    assert planted.returncode == 0, planted.stdout + planted.stderr
    assert f"{DOMAIN_LOGGING_RULE} KEPT" in planted.stdout
    assert f"{FRAMEWORKS_RULE} KEPT" in planted.stdout
