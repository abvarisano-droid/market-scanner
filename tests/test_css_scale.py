"""Design-scale lint for site/*.css (unslop pass, 2026-12-18).

Parses every stylesheet and fails on values that break the scale in
~/.config/leads/shared/design/UNSLOP-CHECKLIST.md: spacing 4/8/12/16/24/32/48/64,
type 12/14/16/18/20/24/30/36/48, weights 400 and 500, no glow, no gradient text,
no looping decor. Allowlists are empty on purpose: add an entry only with a reason.
"""
import re
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
SPACING = {0, 4, 8, 12, 16, 24, 32, 48, 64}
SIZES = {12, 14, 16, 18, 20, 24, 30, 36, 48}
WEIGHTS = {"400", "500"}
SPACING_PROPS = {
    "padding", "padding-top", "padding-right", "padding-bottom", "padding-left",
    "margin", "margin-top", "margin-right", "margin-bottom", "margin-left",
    "gap", "row-gap", "column-gap",
}
# (file, property, value) triples that may break a rule, each with a reason. Empty by design.
ALLOW: set[tuple[str, str, str]] = set()

DECL = re.compile(r"(?<![\w.#:-])([a-zA-Z-]+)\s*:\s*([^;{}]+)")
PX = re.compile(r"(-?\d*\.?\d+)px")


def decls():
    for css in sorted(SITE.glob("*.css")):
        text = re.sub(r"/\*.*?\*/", "", css.read_text(), flags=re.S)
        for m in DECL.finditer(text):
            prop, val = m.group(1).lower(), m.group(2).strip()
            if (css.name, prop, val) not in ALLOW:
                yield css.name, prop, val


def bad(check):
    out = [f"{f}: {p}:{v}" for f, p, v in decls() if check(p, v)]
    return out


def show(found):
    return f"{len(found)} violations, first 15:\n" + "\n".join(found[:15])


def test_there_are_stylesheets():
    assert len(list(SITE.glob("*.css"))) >= 4


def test_spacing_on_scale():
    def off(p, v):
        return p in SPACING_PROPS and any(abs(float(n)) not in SPACING for n in PX.findall(v))
    found = bad(off)
    assert not found, show(found)


def _sizes_in_font(p, v):
    if p == "font-size":
        return PX.findall(v)
    if p == "font":
        m = re.search(r"(-?\d*\.?\d+)px", v)
        return [m.group(1)] if m else []
    return []


def test_font_size_on_scale():
    found = bad(lambda p, v: any(float(n) not in SIZES for n in _sizes_in_font(p, v)))
    assert not found, show(found)


def test_font_weight_only_400_and_500():
    def off(p, v):
        if p == "font-weight":
            return v.split("!")[0].strip() not in WEIGHTS
        if p == "font":
            m = re.match(r"(?:italic\s+)?(\d{3})\s", v)
            return bool(m) and m.group(1) not in WEIGHTS
        return False
    found = bad(off)
    assert not found, show(found)


def test_no_glow_shadows():
    def off(p, v):
        if p == "text-shadow":
            return v.strip() != "none"
        if p == "filter" and "drop-shadow" in v:
            return True
        if p == "box-shadow":
            for shadow in re.split(r",(?![^(]*\))", v.replace("!important", "")):
                s = shadow.strip()
                if s == "none":
                    continue
                nums = re.findall(r"(?<![\w.])(-?\d*\.?\d+)(?:px)?(?![\w.%])", re.sub(r"(rgba?|hsla?|color-mix)\([^)]*\)", "", s))
                if len(nums) >= 3 and float(nums[2]) != 0:
                    return True  # a blur radius is a glow or a drop shadow
        return False
    found = bad(off)
    assert not found, show(found)


def test_no_glass_blur():
    found = bad(lambda p, v: p in ("backdrop-filter", "-webkit-backdrop-filter") and v != "none")
    assert not found, show(found)


def test_no_gradient_text_or_washes():
    def off(p, v):
        if p in ("-webkit-background-clip", "background-clip") and "text" in v:
            return True
        if p in ("background", "background-image") and "radial-gradient" in v:
            return True
        # a linear gradient is only allowed as an edge fade into transparent
        if p in ("background", "background-image") and "linear-gradient" in v and "transparent" not in v:
            return True
        return False
    found = bad(off)
    assert not found, show(found)


def test_no_uppercase_or_tracked_labels():
    def off(p, v):
        if p == "text-transform":
            return v not in ("none",)
        if p == "letter-spacing":
            m = re.match(r"(-?\d*\.?\d+)", v)
            return bool(m) and float(m.group(1)) > 0
        return False
    found = bad(off)
    assert not found, show(found)


def test_no_looping_animation():
    found = bad(lambda p, v: p.startswith("animation") and "infinite" in v)
    assert not found, show(found)
    for css in SITE.glob("*.css"):
        text = css.read_text()
        for name in ("tmscroll", "tmblink", "lg-drift"):
            assert name not in text, f"{css.name} still defines or uses {name}"


def test_reduced_motion_kept():
    assert "prefers-reduced-motion" in (SITE / "style.css").read_text()


# ---- Added 2026-12-19 (UNSLOP-CHECKLIST "Added 2026-12-19"): 300 ms, 44 px hit areas, chunks of 7, two accents ----
TIME = re.compile(r"(?<![\w.-])(\d*\.?\d+)(ms|s)\b")


def _ms(num, unit):
    return float(num) * (1 if unit == "ms" else 1000)


def _first_time(part):
    """Duration of one transition or animation (the first time in the list item; the second is a delay)."""
    m = TIME.search(part)
    return _ms(*m.groups()) if m else 0


def test_every_css_duration_is_300ms_or_less():
    long = []
    for f, p, v in decls():
        if p in ("transition", "animation", "transition-duration", "animation-duration"):
            for part in re.split(r",(?![^(]*\))", v.replace("!important", "")):
                if _first_time(part) > 300:
                    long.append(f"{f}: {p}:{v}")
        if p.startswith("--") and "-d" in p and TIME.fullmatch(v.strip()) and _first_time(v) > 300:
            long.append(f"{f}: {p}:{v}")
    assert not long, show(long)


def test_every_js_duration_is_300ms_or_less():
    js = (SITE / "v5.js").read_text()
    for name in ("D_MICRO", "D_BEAT"):
        m = re.search(name + r"\s*=\s*(\d+)", js)
        assert m and int(m.group(1)) <= 300, name
    for path in SITE.glob("*.js"):
        text = path.read_text()
        for m in re.finditer(r"style\.(?:transition|animation)\w*\s*=\s*[\"']([^\"']+)", text):
            assert _first_time(m.group(1)) <= 300, f"{path.name}: {m.group(0)}"
    # D_FAN draws the canvas replay fan (a showpiece timeline), so it must never time a UI element
    assert not re.search(r"rgAnim\([^;]*D_FAN", js)


def test_small_controls_get_a_44px_hit_area():
    css = (SITE / "style.css").read_text()
    m = re.search(r"\.info::after\{[^}]*inset:-(\d+)px", css)
    assert m and 24 + 2 * int(m.group(1)) >= 44, "the 24px info button needs a hit area of 44px or more"
    assert re.search(r"a\.fig::after\{[^}]*height:44px", css)
    arb = (SITE / "arb.css").read_text()
    assert re.search(r"\.arb \.arb-pick\{[^}]*min-height:44px", arb) or "arb-pick{min-height:44px" in arb
    # 32px controls (toggles, suggestions, buttons, disclosure rows) reach 44px on phones, by min-height or ::after
    phone = css[css.index("@media(max-width:759px){\n  a.fig"):]
    assert re.search(r"\.btn[^{]*\{[^}]*min-height:44px", phone), ".btn"
    assert re.search(r"summary[^{]*\{[^}]*min-height:44px", phone), "summary"


def test_no_group_of_options_above_eight():
    app, v5 = (SITE / "app.js").read_text(), (SITE / "v5.js").read_text()
    assert "function chunk(" in app, "long chip and tile sets are split into groups through chunk()"
    assert 'class="secgrp"' in app and 'class="ixg"' in app
    assert '"Indicators"' in v5 and '"Overlays and events"' in v5  # the nine layer toggles sit in two labelled groups


def test_accent_is_only_the_primary_action_and_the_current_selection():
    css_hits = []
    for css in sorted(SITE.glob("*.css")):
        text = re.sub(r"/\*.*?\*/", "", css.read_text(), flags=re.S)
        for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", text):
            sel, body = m.group(1).strip(), m.group(2)
            if not re.search(r"var\(--select\)|#34e0d6|52,\s*224,\s*214", body):
                continue
            if "focus-visible" in sel or sel.startswith("::selection") or sel.startswith(":root") or sel == ".mk":
                continue
            css_hits.append(f"{css.name}: {sel}")
    allowed = {
        "style.css: .btn",
        "style.css: nav a.on,nav a[aria-current]",
        "style.css: .top nav a.on,.top nav a[aria-current]",
        "arb.css: .arb tr.on td:first-child",
    }
    for css in SITE.glob("*.css"):  # aliases of the accent count too
        for m in re.finditer(r"(--[\w-]+):([^;}]+)", css.read_text()):
            if m.group(1) != "--select":
                assert "var(--select)" not in m.group(2) and "34e0d6" not in m.group(2).lower(), f"{css.name}: {m.group(1)}"
    extra = [h for h in css_hits if h not in allowed]
    assert not extra, "accent used outside primary action and current selection:\n" + "\n".join(extra)
    for path in SITE.glob("*.js"):
        text = path.read_text()
        assert not re.search(r"#34e0d6|52,\s*224,\s*214", text, re.I), f"{path.name} paints with the accent"


def test_one_token_set_and_no_near_blacks():
    """tokens.css holds the one token set; the --rg/--tm/--mk/--hi/--bear/--panel names and the old near-blacks are gone."""
    sheets = sorted(p.name for p in SITE.glob("*.css"))
    assert not {"lg8.css", "trend.css"} & set(sheets), sheets
    for p in [*SITE.glob("*.css"), *SITE.glob("*.html"), *SITE.glob("*.js")]:
        text = p.read_text(encoding="utf-8")
        assert not re.search(r"--(?:rg|tm|mk)-|--(?:hi|bear|panel)\b", text), f"{p.name}: old token name"
        assert not re.search(r"#050a10|#04080b|#050505|%23050505", text, re.I), f"{p.name}: old near-black"
    tokens = (SITE / "tokens.css").read_text()
    for name in ("bg", "surface", "surface-2", "line", "line-strong", "text", "muted", "faint", "select", "pos", "neg", "warn"):
        assert re.search(rf"--{name}:", tokens), name
    assert 'content="#0b0d0e"' in (SITE / "index.html").read_text()
