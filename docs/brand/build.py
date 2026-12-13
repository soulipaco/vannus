"""Builds the README banner and the run-1C chart as SVG, light and dark.

All text and numbers are set by code. The numbers come from docs/RUN-1C.md
(held-out sessions passed: baseline 1/30, claims 0/30, answers 24/30).
Run: python docs/brand/build.py

The social preview (docs/brand/social-preview.png, 1280x640) is rendered from
docs/brand/social-preview.svg with a headless Chromium browser, for example:
  msedge --headless --hide-scrollbars --window-size=1280,640 \
         --screenshot=docs/brand/social-preview.png docs/brand/social-preview.svg
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ACCENT = "#7a8c2e"  # Vannus accent (grain); palette: brand/palette.json in the portfolio workspace
THEMES = {
    "light": {"bg": "#f7f5f0", "ink": "#1e2a32", "muted": "#5b6770", "card": "#ffffff", "line": "#d9d4c7", "blue": "#1f5f8b"},
    "dark": {"bg": "#0d1117", "ink": "#e6edf3", "muted": "#9aa7b2", "card": "#161b22", "line": "#30363d", "blue": "#4f97c9"},
}
SANS = "Inter, 'Segoe UI', system-ui, -apple-system, sans-serif"
MONO = "'JetBrains Mono', Consolas, 'SFMono-Regular', monospace"


def _bubble(x, y, w, text, t, fill=None, stroke=None, color=None):
    fill = fill or t["card"]
    stroke = stroke or t["line"]
    color = color or t["ink"]
    return (f'<rect x="{x}" y="{y}" width="{w}" height="40" rx="10" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>'
            f'<text x="{x + w / 2}" y="{y + 26}" text-anchor="middle" font-family="{SANS}" font-size="15" fill="{color}">{text}</text>')


def banner(t):
    W, H = 1280, 400
    a = ACCENT
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" '
             f'aria-labelledby="title desc">',
             '<title id="title">Vannus</title>',
             '<desc id="desc">Agents ask what they do not know, a person answers once, and every later agent gets it right: '
             'held-out sessions passed went from 1 of 30 to 24 of 30 in a synthetic test.</desc>',
             f'<rect width="{W}" height="{H}" fill="{t["bg"]}"/>',
             f'<text x="64" y="112" font-family="{SANS}" font-size="64" font-weight="700" fill="{t["ink"]}">Vannus</text>',
             f'<text x="64" y="156" font-family="{SANS}" font-size="22" fill="{t["muted"]}">Coding agents ask what they don\'t know.</text>',
             f'<text x="64" y="186" font-family="{SANS}" font-size="22" fill="{t["muted"]}">A person answers once. Every agent gets it right after that.</text>',
             # result chip
             f'<rect x="64" y="236" width="356" height="96" rx="14" fill="{t["card"]}" stroke="{t["line"]}" stroke-width="1.5"/>',
             f'<text x="88" y="268" font-family="{SANS}" font-size="14" fill="{t["muted"]}">Held-out sessions passed, synthetic estate</text>',
             f'<text x="88" y="314" font-family="{MONO}" font-size="34" font-weight="700" fill="{t["muted"]}">1/30</text>',
             f'<text x="196" y="312" font-family="{SANS}" font-size="28" fill="{t["muted"]}">→</text>',
             f'<text x="244" y="314" font-family="{MONO}" font-size="34" font-weight="700" fill="{a}">24/30</text>',
             f'<text x="64" y="364" font-family="{SANS}" font-size="13" fill="{t["muted"]}">Claude Sonnet 5.5 · best case: the answers were known to be right · docs/RUN-1C.md</text>',
             ]
    # mechanism on the right: questions -> one answer -> fact -> agents right
    x0 = 640
    qs = ["Is amount in cents?", "When does the year start?", "Which codes are tests?"]
    for i, q in enumerate(qs):
        parts.append(_bubble(x0, 70 + i * 56, 220, q, t))
    parts.append(f'<path d="M{x0 + 230} 90 C{x0 + 270} 90 {x0 + 270} 146 {x0 + 300} 146 M{x0 + 230} 146 L{x0 + 300} 146 '
                 f'M{x0 + 230} 202 C{x0 + 270} 202 {x0 + 270} 146 {x0 + 300} 146" fill="none" stroke="{t["line"]}" stroke-width="2"/>')
    parts.append(_bubble(x0 + 300, 126, 150, "answered once", t, fill=t["card"], stroke=a, color=a))
    parts.append(f'<path d="M{x0 + 455} 146 L{x0 + 500} 146" stroke="{a}" stroke-width="2.5" marker-end="url(#arr)"/>')
    parts.append(f'<rect x="{x0 + 506}" y="118" width="108" height="56" rx="12" fill="{a}"/>'
                 f'<text x="{x0 + 560}" y="143" text-anchor="middle" font-family="{SANS}" font-size="14" font-weight="700" fill="#ffffff">approved</text>'
                 f'<text x="{x0 + 560}" y="162" text-anchor="middle" font-family="{SANS}" font-size="14" font-weight="700" fill="#ffffff">fact</text>')
    parts.append(f'<path d="M{x0 + 560} 178 L{x0 + 560} 246" stroke="{a}" stroke-width="2.5" marker-end="url(#arr)"/>')
    for i in range(4):
        cx = x0 + 300 + i * 80
        parts.append(f'<rect x="{cx}" y="256" width="66" height="66" rx="12" fill="{t["card"]}" stroke="{t["line"]}" stroke-width="1.5"/>'
                     f'<text x="{cx + 33}" y="284" text-anchor="middle" font-family="{SANS}" font-size="13" fill="{t["muted"]}">agent</text>'
                     f'<text x="{cx + 33}" y="308" text-anchor="middle" font-family="{SANS}" font-size="20" font-weight="700" fill="{a}">✓</text>')
    parts.append(f'<text x="{x0 + 300}" y="346" font-family="{SANS}" font-size="13" fill="{t["muted"]}">every later agent receives it</text>')
    parts.insert(1, f'<defs><marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
                    f'<path d="M0 0 L10 5 L0 10 z" fill="{a}"/></marker></defs>')
    parts.append("</svg>")
    return "".join(parts)


def chart(t):
    W, H = 880, 300
    rows = [("Baseline: no facts", 1, t["muted"]), ("Claims: what agents wrote down", 0, t["muted"]),
            ("Answers: a person answered the agents' questions", 24, ACCENT)]
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-labelledby="t d">',
             '<title id="t">Run 1C: held-out sessions passed</title>',
             '<desc id="d">Bar chart. Baseline 1 of 30, claims 0 of 30, answers 24 of 30 held-out sessions passed, Claude Sonnet 5.5, synthetic estate.</desc>',
             f'<rect width="{W}" height="{H}" fill="{t["bg"]}"/>',
             f'<text x="32" y="44" font-family="{SANS}" font-size="20" font-weight="700" fill="{t["ink"]}">Held-out sessions passed, out of 30</text>',
             f'<text x="32" y="70" font-family="{SANS}" font-size="14" fill="{t["muted"]}">Run 1C · Claude Sonnet 5.5 · synthetic estate with six traps · docs/RUN-1C.md</text>']
    x, maxw = 32, 560
    for i, (label, n, color) in enumerate(rows):
        y = 104 + i * 62
        parts.append(f'<text x="{x}" y="{y}" font-family="{SANS}" font-size="15" fill="{t["ink"]}">{label}</text>')
        parts.append(f'<rect x="{x}" y="{y + 10}" width="{maxw}" height="22" rx="6" fill="{t["line"]}" opacity="0.5"/>')
        if n:
            parts.append(f'<rect x="{x}" y="{y + 10}" width="{maxw * n / 30:.1f}" height="22" rx="6" fill="{color}"/>')
        parts.append(f'<text x="{x + maxw + 16}" y="{y + 27}" font-family="{MONO}" font-size="18" font-weight="700" '
                     f'fill="{color if n else t["muted"]}">{n} / 30</text>')
    parts.append("</svg>")
    return "".join(parts)


def social_preview(t):
    """The light banner on a 1280x640 card, with the repository's address under it."""
    W, H = 1280, 640
    inner = banner(t).split(">", 1)[1].rsplit("</svg>", 1)[0]  # drop the banner's own <svg> wrapper
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
            f'<rect width="{W}" height="{H}" fill="{t["bg"]}"/>'
            f'<g transform="translate(0 50)">{inner}</g>'
            f'<rect x="64" y="540" width="{W - 128}" height="1.5" fill="{t["line"]}"/>'
            f'<text x="64" y="584" font-family="{MONO}" font-size="20" fill="{t["ink"]}">github.com/soulipaco/vannus</text>'
            f'<text x="{W - 64}" y="584" text-anchor="end" font-family="{SANS}" font-size="18" fill="{t["muted"]}">'
            f'Prototype · synthetic data · MIT</text>'
            '</svg>')


def main():
    (ROOT / "docs/brand").mkdir(parents=True, exist_ok=True)
    (ROOT / "docs/img").mkdir(parents=True, exist_ok=True)
    for name, t in THEMES.items():
        (ROOT / f"docs/brand/banner-{name}.svg").write_text(banner(t), encoding="utf-8")
        (ROOT / f"docs/img/run-1c-{name}.svg").write_text(chart(t), encoding="utf-8")
    (ROOT / "docs/brand/social-preview.svg").write_text(social_preview(THEMES["light"]), encoding="utf-8")


if __name__ == "__main__":
    main()
