from __future__ import annotations

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "sage" / "static"


def test_static_assets_exist():
    for name in (
        "landing.html",
        "landing.js",
        "workspace.html",
        "app.js",
        "styles.css",
    ):
        path = STATIC / name
        assert path.is_file(), f"missing static asset: {name}"
        assert path.stat().st_size > 0


def test_css_has_no_px_units_or_banned_effects():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert not re.search(r"\d+px\b", css), "px units are banned in shipped CSS"
    lowered = css.lower()
    assert "gradient" not in lowered
    assert "box-shadow" not in lowered
    assert "backdrop-filter" not in lowered
    assert "text-shadow" not in lowered
    assert "blur(" not in lowered


def test_css_font_sizes_follow_kurso_scale():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    # Root reset 100% is fine; every authored size stays in rem/em and matches
    # kurso.kuyacarlo.dev's compact scale (body .9375rem, minimum .6875rem).
    css = re.sub(r"html\s*\{[^}]*\}", "", css)
    values = re.findall(r"font-size:\s*([0-9.]+)(rem|em|px|%)", css)
    assert values, "expected explicit font-size declarations"
    for number, unit in values:
        assert unit in {"rem", "em"}, f"unexpected font-size unit: {number}{unit}"
        assert float(number) >= 0.6875, f"font-size below kurso floor: {number}{unit}"
    assert "font-size: 0.9375rem" in css
    assert "clamp(2.125rem, 4.2vw, 3.25rem)" in css


def test_pages_have_no_dead_links_or_eyebrow_patterns():
    for name in ("landing.html", "workspace.html"):
        html = (STATIC / name).read_text(encoding="utf-8")
        assert 'href="#"' not in html, f"{name} has a dead href"
        assert "<h1" in html, f"{name} needs a level-one heading"
        assert "/static/styles.css" in html


def test_landing_links_to_workspace_and_real_upstream():
    html = (STATIC / "landing.html").read_text(encoding="utf-8")
    assert 'href="/workspace"' in html
    assert "kurso.kuyacarlo.dev" in html
    assert "legacy.ched.gov.ph" in html
    assert 'id="sample-brief"' in html
    assert 'id="how-it-works"' in html
    assert 'id="ched-grounding"' in html


def test_workspace_exposes_program_first_flow_and_dialog():
    html = (STATIC / "workspace.html").read_text(encoding="utf-8")
    assert 'id="program-form"' in html
    assert 'id="program-list"' in html
    assert 'id="change-program"' in html
    assert 'id="syllabus-dialog"' in html
    assert "<textarea" in html
    assert "Upload Syllabus" in html

    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "/api/programs" in js
    assert "/api/syllabi" in js
    assert "study-brief" in js
    assert "navigator.clipboard.writeText" in js
    assert 'query = "Elementary Education"' not in js
