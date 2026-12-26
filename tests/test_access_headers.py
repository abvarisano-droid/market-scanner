"""Every response carries safe headers, and the pages obey the content policy."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"


def headers():
    rules = json.loads((ROOT / "vercel.json").read_text())["headers"]
    return {h["key"]: h["value"] for r in rules if r["source"] == "/(.*)" for h in r["headers"]}


def test_every_response_carries_safe_headers():
    h = headers()
    csp = h["Content-Security-Policy"]
    for part in ("default-src 'self'", "script-src 'self'", "object-src 'none'", "base-uri 'none'",
                 "form-action 'self'", "frame-ancestors 'none'"):
        assert part in csp
    assert not re.search(r"unsafe|\*|https?:", re.search(r"script-src[^;]*", csp).group(0))
    assert h["X-Content-Type-Options"] == "nosniff"
    assert h["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "camera=(), microphone=(), geolocation=()" in h["Permissions-Policy"]


def test_no_inline_script_or_handler_the_policy_would_block():
    for page in SITE.glob("*.html"):
        html = page.read_text(encoding="utf-8")
        assert not re.search(r"<script(?![^>]*\bsrc=)(?![^>]*ld\+json)[^>]*>\s*\S", html), page.name
    for file in [*SITE.glob("*.html"), *SITE.glob("*.js")]:
        text = file.read_text(encoding="utf-8")
        assert not re.search(r"<[a-z][^>']*\son[a-z]+\s*=\s*[\"']|[\"']javascript:", text, re.I), file.name


def test_lookup_answer_is_announced_to_screen_readers():
    app = (SITE / "app.js").read_text(encoding="utf-8")
    assert '<p class="sr" id="lstat" role="status"></p>' in app
    assert 'getElementById("lstat").textContent' in app
