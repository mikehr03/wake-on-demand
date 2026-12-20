"""Tests for the Home Assistant integration. Run with:

    pip install pytest-homeassistant-custom-component
    pytest -c tests_ha/pytest.ini tests_ha
"""

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

pytest_plugins = ["pytest_homeassistant_custom_component"]

URL = "http://wod.local:8080"
TOKEN = "t" * 20


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
def state():
    return json.loads((ROOT / "tests_ha" / "fixtures" / "state.json").read_text())
