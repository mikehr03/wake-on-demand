"""THIRD-PARTY-NOTICES.md must name every Python package that ends up in the container image."""
import re
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parent.parent


def norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def installed_with(requirements):
    """The packages in requirements.txt and everything they pull in."""
    todo, seen = [Requirement(r) for r in requirements], set()
    while todo:
        req = todo.pop()
        if norm(req.name) in seen or (req.marker and not req.marker.evaluate({"extra": ""})):
            continue
        seen.add(norm(req.name))
        todo += [Requirement(r) for r in metadata.requires(req.name) or []]
    return seen


def test_notices_name_every_installed_package():
    text = (ROOT / "THIRD-PARTY-NOTICES.md").read_text()
    table = text.split("### Python packages")[1].split("### Base system")[0]
    listed = {norm(n) for n in re.findall(r"^\| \[([\w.-]+)\]", table, re.M)}
    lines = (ROOT / "requirements.txt").read_text().splitlines()
    used = installed_with(r for r in lines if r.strip() and not r.startswith("#"))
    assert used and used <= listed, used - listed


def test_linked_license_texts_exist():
    text = (ROOT / "THIRD-PARTY-NOTICES.md").read_text()
    links = re.findall(r"\]\((?!https?:)([^)#]+)", text)
    assert links and all((ROOT / link).is_file() for link in links)
