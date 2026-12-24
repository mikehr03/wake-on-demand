"""Checks for the Home Assistant integration that run without Home Assistant.

The integration's own tests are in tests_ha/ (they need pytest-homeassistant-custom-component).
"""

import json
import pathlib
import re

from test_pr3 import SSH_SLEEP, make_app, slept  # noqa: F401 - fixture
from test_pr8 import TOK, reconfigure

ROOT = pathlib.Path(__file__).resolve().parent.parent
INT = ROOT / "custom_components" / "wake_on_demand"


def keys(d, prefix=""):
    out = set()
    for k, v in d.items():
        out.add(prefix + k)
        if isinstance(v, dict):
            out |= keys(v, prefix + k + ".")
    return out


def test_manifest_and_hacs_files():
    manifest = json.loads((INT / "manifest.json").read_text())
    assert manifest["domain"] == "wake_on_demand" and manifest["config_flow"] is True
    assert list(manifest)[:2] == ["domain", "name"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", manifest["version"])
    hacs = json.loads((ROOT / "hacs.json").read_text())
    assert hacs["name"] and hacs["homeassistant"]
    assert manifest["version"] in (ROOT / "CHANGELOG.md").read_text()


def test_translations_match():
    """Custom integrations have no strings.json, translations/en.json is the source."""
    assert not (INT / "strings.json").exists()
    en, de = (json.loads((INT / "translations" / f"{lang}.json").read_text()) for lang in ("en", "de"))
    assert keys(de) == keys(en)


def test_home_assistant_readmes_name_the_docker_service():
    """Home Assistant shows README.<language>.md instead of README.md; the GitHub page stays as it is."""
    for lang in ("en", "de"):
        text = (ROOT / f"README.{lang}.md").read_text()
        assert "Docker" in text and "docs/installation.md" in text, lang
        for link in re.findall(r"\]\((?!https?:|#)([^)#]+)", text):
            assert (ROOT / link).exists(), (lang, link)


def test_every_entity_has_a_name():
    entity = json.loads((INT / "translations" / "en.json").read_text())["entity"]
    code = "\n".join(p.read_text() for p in INT.glob("*.py"))
    used = set(re.findall(r'\(key="(\w+)"', code))                           # sensor descriptions
    used |= set(re.findall(r'"(\w+)": \((?:Binary|None)', code))             # binary sensors
    named = {k for platform in entity.values() for k in platform}
    assert used and used <= named, used - named


def test_app_state_matches_the_integration_fixture(tmp_path, slept):
    """The integration is tested against tests_ha/fixtures/state.json; it must look like the real API."""
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    reconfigure(app, tmp_path, {"api_tokens": {"ha": {"token": TOK, "scopes": ["status", "control"]}},
                                "jobs": {"import": {"server": "big", "steps": ["wake"]}}})
    app.config["EVENTS"].kv_set("job:import", '{"status": "ok", "started": 1, "finished": 2, "step": 1, "steps": 1}')
    real = app.test_client().get("/v1/state", headers={"X-Wake-Token": TOK}).get_json()
    fixture = json.loads((ROOT / "tests_ha" / "fixtures" / "state.json").read_text())
    assert set(real) == set(fixture)
    assert set(real["servers"]["big"]) == set(fixture["servers"]["big"])
    assert set(real["servers"]["big"]["switches"]) == set(fixture["servers"]["big"]["switches"])
    assert set(real["jobs"]["import"]) == set(fixture["jobs"]["import"])
    assert set(real["jobs"]["import"]["last"]) == set(fixture["jobs"]["import"]["last"])
