"""The dashboard shell: controls the design relies on, and pages that share its look."""
import re

import dashboard
import family
import waiting_page

STATIC = dashboard.STATIC_DIR
HTML = (STATIC / "index.html").read_text()
JS = (STATIC / "app.js").read_text()


def test_language_switch_on_login_and_in_header():
    login, main = HTML.split('<div id="main"', 1)
    for part in (login, main.split("</header>")[0]):
        assert 'data-lang="de"' in part and 'data-lang="en"' in part


def test_every_id_used_by_the_script_exists():
    ids = set(re.findall(r'\bid="([\w-]+)"', HTML))
    used = set(re.findall(r'\$\("#([\w-]+)"\)', JS))
    assert used - ids == set()


def test_page_titles_and_new_labels_are_translated():
    german = JS.split("const DE = {", 1)[1].split("\n};", 1)[0]
    for key in ("Overview", "Statistics", "History", "Settings", "Servers", "Appearance", "is awake", "is asleep",
                "Discard", "Save", "{n} changes", "was {v}", "Discard unsaved changes?"):
        assert f'"{key}":' in german, key


def test_waiting_and_family_page_show_the_icon():
    page = family.render_page(family.FamilyConfig(), "de", [], False)
    assert waiting_page.MARK in page and "{{" not in page.split("</style>")[0]
