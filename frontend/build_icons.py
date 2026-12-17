#!/usr/bin/env python3
"""
Build a tiny Tabler-icons subset containing ONLY the icons this project uses.

Why: the full icon webfont is a ~258 KB stylesheet (render-blocking) plus a
~540 KB font. The app uses ~100 icons, so the subset is a few KB each and is
served from our own domain (no extra DNS/TLS round-trip, works offline).

Run from the repo (needs `npm install` once inside frontend/):

    python3 frontend/build_icons.py            # rebuild the subset
    python3 frontend/build_icons.py --check    # fail if a used icon is missing

Run it again whenever you start using a NEW icon, e.g. <i class="ti ti-rocket">.
"""
import re
import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "frontend" / "node_modules" / "@tabler" / "icons-webfont"
OUT_CSS = ROOT / "static" / "vendor" / "tabler" / "tabler-icons.subset.css"
OUT_FONT = ROOT / "static" / "vendor" / "tabler" / "fonts" / "tabler-icons.subset.woff2"
OUT_FONT_FILLED = ROOT / "static" / "vendor" / "tabler" / "fonts" / "tabler-icons-filled.subset.woff2"

SCAN_DIRS = ["templates", "trip", "accounts", "notifications", "static", "tripbudgetmonitor"]
SCAN_EXT = {".html", ".js", ".py", ".json", ".css"}
SKIP_PARTS = {"node_modules", "vendor", "staticfiles", "migrations", "__pycache__"}
SKIP_FILES = {"tailwind.css", "tabler-icons.subset.css"}

# an icon class is "ti-<name>"; the bare "ti" base class is handled separately
ICON_RE = re.compile(r"(?<![\w-])ti-([a-z0-9]+(?:-[a-z0-9]+)*)")


def used_icons():
    found = {}
    for d in SCAN_DIRS:
        for p in (ROOT / d).rglob("*"):
            if not p.is_file() or p.suffix not in SCAN_EXT or p.name in SKIP_FILES:
                continue
            if SKIP_PARTS & set(p.relative_to(ROOT).parts):
                continue
            for m in ICON_RE.finditer(p.read_text(errors="ignore")):
                found.setdefault(m.group(1), set()).add(str(p.relative_to(ROOT)))
    return found


def icon_codepoints(css_text):
    """{'plane': 0xeb6f, ...} from the stock stylesheet."""
    return {
        name: int(code, 16)
        for name, code in re.findall(r'\.ti-([a-z0-9-]+):before\{content:"\\([0-9a-f]+)"\}', css_text)
    }


def main():
    check_only = "--check" in sys.argv
    if not PKG.exists():
        sys.exit("Run `npm install` inside frontend/ first (needs @tabler/icons-webfont).")

    version = re.search(r'"version":\s*"([^"]+)"', (PKG / "package.json").read_text()).group(1)
    stock_css = (PKG / "dist" / "tabler-icons.min.css").read_text()
    filled_css = (PKG / "dist" / "tabler-icons-filled.min.css").read_text()
    table = icon_codepoints(stock_css)
    table_filled = icon_codepoints(filled_css)

    used = used_icons()
    # Class names that are page-local (not Tabler icons) simply won't be in the table.
    wanted = {n: table[n] for n in used if n in table}
    # Older Tabler versions called these "<name>-filled" inside the main font; 3.x moved them to a
    # separate font where the class is just "<name>". Map the legacy class names (used in the
    # templates) onto the new font so the icons keep working.
    wanted_filled = {
        n: table_filled[n[: -len("-filled")]]
        for n in used
        if n not in table and n.endswith("-filled") and n[: -len("-filled")] in table_filled
    }

    if check_only:
        built = OUT_CSS.read_text() if OUT_CSS.exists() else ""
        missing = sorted(n for n in list(wanted) + list(wanted_filled) if f".ti-{n}:before" not in built)
        if missing:
            sys.exit("Icons used in the code but missing from the subset: " + ", ".join(missing)
                     + "\nRun: python3 frontend/build_icons.py")
        print(f"OK - all {len(wanted) + len(wanted_filled)} icons in use are in the subset.")
        return

    # ---- fonts: subset the stock fonts down to the wanted glyphs ----------
    def subset_font(src, dest, cps):
        opts = subset.Options()
        opts.flavor = "woff2"
        opts.layout_features = []          # icons are plain codepoint -> glyph
        opts.hinting = False
        opts.notdef_outline = False
        opts.name_IDs = [1, 2]
        font = TTFont(str(src))
        sub = subset.Subsetter(opts)
        sub.populate(unicodes=sorted(set(cps)))
        sub.subset(font)
        dest.parent.mkdir(parents=True, exist_ok=True)
        font.flavor = "woff2"
        font.save(str(dest))
        return TTFont(str(dest)).getBestCmap()

    cmap = subset_font(PKG / "dist" / "fonts" / "tabler-icons.woff2", OUT_FONT, wanted.values())
    lost = [n for n, cp in wanted.items() if cp not in cmap]
    if wanted_filled:
        cmap_f = subset_font(PKG / "dist" / "fonts" / "tabler-icons-filled.woff2", OUT_FONT_FILLED,
                             wanted_filled.values())
        lost += [n for n, cp in wanted_filled.items() if cp not in cmap_f]
    elif OUT_FONT_FILLED.exists():
        OUT_FONT_FILLED.unlink()
    if lost:
        sys.exit("Glyphs lost while subsetting: " + ", ".join(lost))

    # ---- css: base class + only the wanted :before rules ------------------
    base_rule = re.search(r"\.ti\{[^}]*\}", stock_css)
    if not base_rule:
        sys.exit("Could not find the .ti base rule in the stock CSS.")
    lines = [
        f"/*! Tabler Icons {version} (MIT) - subset of the icons used by Trip Budget Monitor.",
        "    Generated by frontend/build_icons.py - do not edit by hand. */",
        '@font-face{font-family:"tabler-icons";font-style:normal;font-weight:400;font-display:block;'
        f'src:url("./fonts/tabler-icons.subset.woff2?v={version}") format("woff2")}}',
        base_rule.group(0),
    ]
    for name in sorted(wanted):
        lines.append(f'.ti-{name}:before{{content:"\\{wanted[name]:04x}"}}')
    if wanted_filled:
        # Tabler 3.x ships "-filled" icons as a separate font family.
        lines.insert(3, '@font-face{font-family:"tabler-icons-filled";font-style:normal;font-weight:400;'
                        'font-display:block;'
                        f'src:url("./fonts/tabler-icons-filled.subset.woff2?v={version}") format("woff2")}}')
        for name in sorted(wanted_filled):
            lines.append(f'.ti-{name}:before{{content:"\\{wanted_filled[name]:04x}";'
                         f'font-family:"tabler-icons-filled"}}')
    OUT_CSS.write_text("\n".join(lines) + "\n")
    total = OUT_FONT.stat().st_size + (OUT_FONT_FILLED.stat().st_size if wanted_filled else 0)
    print(f"Tabler {version}: {len(wanted)} outline + {len(wanted_filled)} filled icons | "
          f"css {OUT_CSS.stat().st_size/1024:.1f} KB | font(s) {total/1024:.1f} KB")
    unknown = sorted(n for n in used if n not in table and n not in wanted_filled)
    if unknown:
        print("Ignored (not Tabler icons, probably your own CSS classes):", ", ".join(unknown))


if __name__ == "__main__":
    main()
