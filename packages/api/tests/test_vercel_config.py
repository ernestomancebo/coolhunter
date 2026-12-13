"""Static checks of vercel.json: the two services, the API_URL binding, the cron.

Only Vercel can tell whether the deployment works; these keep the file pointing
at things that exist in the repo and keep the api off the public routes.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "vercel.json"
WEB_ROOT = ROOT / "apps" / "web"


def _config() -> dict:
    return json.loads(CONFIG.read_text())


def _service_root(name: str) -> Path:
    return (ROOT / _config()["services"][name]["root"]).resolve()


def test_declares_the_schema():
    assert _config()["$schema"] == "https://openapi.vercel.sh/vercel.json"


def test_has_exactly_the_web_and_api_services():
    assert set(_config()["services"]) == {"web", "api"}


def test_web_is_the_nextjs_app_built_with_pnpm():
    web = _config()["services"]["web"]
    assert _service_root("web") == WEB_ROOT
    assert web["framework"] == "nextjs"
    assert web["installCommand"].startswith("pnpm install")
    assert (WEB_ROOT / "pnpm-lock.yaml").is_file()


def test_api_is_a_container_built_from_the_repo_root():
    api = _config()["services"]["api"]
    assert api["runtime"] == "container"
    # The Dockerfile copies pyproject.toml, uv.lock and packages/*, so the build
    # context (the service root) must be the repository root.
    assert _service_root("api") == ROOT
    dockerfile = _service_root("api") / api["entrypoint"]
    assert dockerfile == ROOT / "packages" / "api" / "shopper.Dockerfile"
    assert dockerfile.is_file()
    assert dockerfile.with_name(dockerfile.name + ".dockerignore").is_file()


def test_the_image_listens_on_port():
    cmd = (ROOT / "packages" / "api" / "shopper.Dockerfile").read_text()
    assert "--port ${PORT" in cmd


def test_web_gets_the_api_url_through_a_binding():
    bindings = _config()["services"]["web"]["bindings"]
    assert bindings == [
        {"type": "service", "service": "api", "format": "url", "env": "API_URL"}
    ]
    assert "env.API_URL" in (WEB_ROOT / "lib" / "env.ts").read_text()


def test_the_api_has_no_bindings_of_its_own():
    assert "bindings" not in _config()["services"]["api"]


def test_only_web_is_publicly_routed():
    rewrites = _config()["rewrites"]
    targets = {r["destination"]["service"] for r in rewrites}
    assert targets == {"web"}
    assert {"source": "/(.*)", "destination": {"service": "web"}} in rewrites
    assert "routes" not in _config()


def test_the_daily_cron_hits_the_purge_route_in_web():
    crons = _config()["crons"]
    assert len(crons) == 1
    (cron,) = crons
    assert cron["path"] == "/api/cron/purge"
    # Hobby allows one run a day: minute and hour fixed, every day.
    assert re.fullmatch(r"\d{1,2} \d{1,2} \* \* \*", cron["schedule"])
    route = WEB_ROOT / "app" / "api" / "cron" / "purge" / "route.ts"
    assert route.is_file()
    # Vercel Cron sends GET.
    assert "export async function GET" in route.read_text()


def test_no_build_keys_at_the_top_level():
    # With services, these belong inside a service.
    top = set(_config())
    forbidden = {
        "framework",
        "buildCommand",
        "installCommand",
        "devCommand",
        "outputDirectory",
        "functions",
    }
    assert top & forbidden == set()


def test_functions_run_beside_the_database():
    # The Neon project is in AWS us-west-2 (Oregon); pdx1 is Portland. In iad1 each
    # database round trip took about 67 ms and a chat turn made over 30 of them.
    assert _config()["regions"] == ["pdx1"]
