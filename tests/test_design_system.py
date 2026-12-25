"""Tests for the files of the `design-system` skill: DESIGN.md and tokens.css have the same colours, scales, type levels
and fixed sizes, components.css uses tokens only, and the colours can be read in both themes."""

import re

import pytest

from helpers import ROOT

FOLDER = ROOT / "skills" / "design-system"
DESIGN = (FOLDER / "DESIGN.md").read_text(encoding="utf-8")
TOKENS = (FOLDER / "tokens.css").read_text(encoding="utf-8")
COMPONENTS = (FOLDER / "components.css").read_text(encoding="utf-8")
CSS_COLORS = {n: (a, b) for n, a, b in re.findall(r"--color-([\w-]+): light-dark\((#\w{6}), (#\w{6})\);", TOKENS)}
THEMES = ("light", "dark")
STATES = ("accent", "success", "warning", "danger")
SURFACES = ("surface", "surface-raised", "surface-muted")
TEXT_PAIRS = [
    *((text, surface) for text in ("text", "text-soft", "text-muted", *STATES) for surface in SURFACES),
    *((state, f"{state}-soft") for state in STATES),
    *(("text", f"{state}-soft") for state in STATES),
    ("text-muted", "accent-soft"),
    ("on-primary", "primary"),
    ("on-primary", "primary-hover"),
]
CONTROL_PAIRS = [("line-control", surface) for surface in SURFACES]


def design_colors(theme):
    block = re.search(rf"^  {theme}:\n((?:    .+\n)+)", DESIGN, re.M).group(1)
    return dict(re.findall(r'^    ([\w-]+): "(#\w{6})"$', block, re.M))


def contrast(one, two):
    def luminance(color):
        parts = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        red, green, blue = (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    dark, light = sorted((luminance(one), luminance(two)))
    return (light + 0.05) / (dark + 0.05)


@pytest.mark.parametrize("index, theme", list(enumerate(THEMES)))
def test_design_and_css_have_the_same_colors(index, theme):
    # Risk: a colour is changed in one file only, and agents build with the other one.
    assert CSS_COLORS
    assert design_colors(theme) == {name: pair[index] for name, pair in CSS_COLORS.items()}


@pytest.mark.parametrize("group, prefix", [("spacing", "space"), ("rounded", "radius")])
def test_design_and_css_have_the_same_scales(group, prefix):
    block = re.search(rf"^{group}:\n((?:  .+\n)+)", DESIGN, re.M).group(1)
    design = dict(re.findall(r'^  "?(\w+)"?: (\d+px)$', block, re.M))
    assert design
    assert design == dict(re.findall(rf"--{prefix}-(\w+): (\d+px);", TOKENS))


@pytest.mark.parametrize("index, theme", list(enumerate(THEMES)))
def test_colors_have_enough_contrast(index, theme):
    # Risk: a new shade that looks fine to its author cannot be read by others.
    pairs = [(*pair, 4.5) for pair in TEXT_PAIRS] + [(*pair, 3.0) for pair in CONTROL_PAIRS]
    ratios = {(a, b): (contrast(CSS_COLORS[a][index], CSS_COLORS[b][index]), least) for a, b, least in pairs}
    assert not {pair: round(ratio, 2) for pair, (ratio, least) in ratios.items() if ratio < least}, theme


def test_design_and_css_have_the_same_type_levels():
    block = re.search(r"^typography:\n((?:  .+\n)+)", DESIGN, re.M).group(1)
    level = r"  ([\w-]+):\n    fontFamily: .+\n    fontSize: (\d+px)\n    fontWeight: (\d+)\n    lineHeight: ([\d.]+)\n"
    design = {name: (weight, size, line) for name, size, weight, line in re.findall(level, block)}
    css = {n: rest for n, *rest in re.findall(r"^  --text-([\w-]+): (\d+) (\d+px)/([\d.]+) var", TOKENS, re.M)}
    assert len(design) > 5
    assert design == {name: tuple(rest) for name, rest in css.items()}


def test_design_and_css_have_the_same_fixed_sizes():
    sizes = re.findall(r"^\| `(--[\w-]+)` \| (\d+px) \|", DESIGN, re.M)
    assert len(sizes) > 3
    assert [pair for pair in sizes if not re.search(rf"^  {pair[0]}: {pair[1]};", TOKENS, re.M)] == []


def test_components_use_only_tokens_and_no_left_or_right():
    # Risk: a literal colour ignores the dark theme, a physical side breaks Hebrew, a misspelt token gives nothing.
    rules = re.sub(r"/\*.*?\*/", "", COMPONENTS, flags=re.S)
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgb|hsl|oklch)a?\(", rules)
    assert not re.findall(r"font(?:-size)?: [^;]*\d(?:px|rem|em)", rules)
    assert not re.findall(r"(?:margin|padding|border)-(?:left|right)|text-align: (?:left|right)", rules)
    used = set(re.findall(r"var\((--[\w-]+)", rules))
    assert used - set(re.findall(r"^\s*(--[\w-]+):", TOKENS, re.M)) == set()


def test_classes_named_in_the_design_exist():
    table = DESIGN.split("## Components", 1)[1].split("Calendar:", 1)[0]
    named = {
        n for row in re.findall(r"^\| [^|]+ \| ([^|]*`[^|]*) \|", table, re.M) for n in re.findall(r"`([\w-]+)`", row)
    }
    assert len(named) > 10
    assert {name for name in named if not re.search(rf"^\.{name}(?: \{{|,$)", COMPONENTS, re.M)} == set()
