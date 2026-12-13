"""Draws the README pictures from docs/img/run-1c-records.json, light and dark.

Every value in a picture is read from that file (copied from the run-1C records by
docs/brand/extract_records.py) or from `vannus demo`'s output. Text is set by code.

Outputs
  docs/brand/hero-{light,dark}.webp       the first-screen picture
  docs/brand/social-preview.png           the light hero at 1280x640, for the repository's social preview
  docs/brand/lockup-{light,dark}.svg      mark and name
  docs/img/look-{gaps,gate,release,demo}-{light,dark}.webp
  docs/img/sessions-{light,dark}.svg      run 1C, every held-out session
  docs/img/loop-{light,dark}.svg          how it works

Run from the repository root (needs Microsoft Edge or Chrome for the rasters):
  uv run --with pillow python docs/brand/screens.py
"""

from __future__ import annotations

import html
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = json.loads((ROOT / "docs/img/run-1c-records.json").read_text("utf-8"))

THEMES = {
    "light": dict(bg="#f7f5f0", ink="#1e2a32", muted="#5b6770", faint="#8a948f", card="#ffffff", line="#ddd8cb",
                  soft="#efece4", blue="#1f5f8b", accent="#6f8226", accent_soft="#e9eed6", bad="#b0472f",
                  bad_soft="#f6e3dd", term="#141a1f", term_ink="#e8edf1", term_muted="#93a1ab", shadow="0 18px 40px rgba(30,42,50,.14)"),
    "dark": dict(bg="#0d1117", ink="#e6edf3", muted="#9aa7b2", faint="#6e7a84", card="#161b22", line="#30363d",
                 soft="#1c222a", blue="#58a6ff", accent="#a8bf4a", accent_soft="#232b16", bad="#f0886c",
                 bad_soft="#3a1f19", term="#0a0e12", term_ink="#e6edf3", term_muted="#8b98a3", shadow="0 18px 40px rgba(0,0,0,.55)"),
}
SANS = "'Segoe UI', Inter, system-ui, sans-serif"
MONO = "'Cascadia Mono', Consolas, 'SFMono-Regular', monospace"
E = html.escape


def fmt(v: float) -> str:
    return f"{v:g}"


# ---------------------------------------------------------------- shared CSS

def css(t: dict) -> str:
    return f"""
*{{box-sizing:border-box;margin:0;padding:0}}
html,body{{background:{t['bg']};color:{t['ink']};font-family:{SANS};-webkit-font-smoothing:antialiased}}
.mono{{font-family:{MONO}}}
.card{{background:{t['card']};border:1px solid {t['line']};border-radius:16px;box-shadow:{t['shadow']}}}
.term{{background:{t['term']};color:{t['term_ink']};border-radius:16px;box-shadow:{t['shadow']};overflow:hidden;border:1px solid {t['line']}}}
.bar{{display:flex;align-items:center;gap:8px;padding:12px 16px;border-bottom:1px solid rgba(255,255,255,.08)}}
.dot{{width:11px;height:11px;border-radius:50%}}
.bar .t{{margin-left:10px;font:13px {MONO};color:{t['term_muted']}}}
.ok{{color:{t['accent']}}} .bad{{color:{t['bad']}}} .muted{{color:{t['muted']}}}
.pill{{display:inline-block;font:600 12px {SANS};padding:3px 9px;border-radius:999px;letter-spacing:.02em}}
.pill.ok{{background:{t['accent_soft']};color:{t['accent']}}}
.pill.bad{{background:{t['bad_soft']};color:{t['bad']}}}
.pill.n{{background:{t['soft']};color:{t['muted']}}}
"""


def page(t: dict, w: int, h: int, body: str, extra: str = "") -> str:
    return (f"<!doctype html><meta charset=utf-8><style>{css(t)}html,body{{width:{w}px;height:{h}px;overflow:hidden}}"
            f"{extra}</style>{body}")


def marks(rows: list[bool], t: dict, size: int = 14) -> str:
    out = []
    for p in rows:
        if p:
            out.append(f'<span style="display:inline-block;width:{size}px;height:{size}px;border-radius:50%;'
                       f'background:{t["accent"]};margin-right:5px"></span>')
        else:
            out.append(f'<span style="display:inline-block;width:{size}px;height:{size}px;border-radius:50%;'
                       f'border:2px solid {t["bad"]};margin-right:5px;opacity:.85"></span>')
    return "".join(out)


# ---------------------------------------------------------------- hero

def hero(t: dict) -> str:
    p1, h1, cents = DATA["practice_p1"], DATA["heldout_h1"], DATA["cents"]
    gap = next(g for g in DATA["gaps"] if g["subject"] == "column:estate.sales.deposits.amount")
    rep = cents["replay"]
    h1_rows = DATA["sessions"]["H1"]
    before = [r for r in h1_rows if r["arm"] == "baseline"]
    after = [r for r in h1_rows if r["arm"] == "answers"]
    totals = {a: [r["passed"] for k, rows in DATA["sessions"].items() for r in rows if r["arm"] == a]
              for a in ("baseline", "claims", "answers")}
    unchanged = [k for k in rep if k.startswith("P") and k != "P1" and rep[k]["baseline"]["value"] == rep[k]["candidate"]["value"]]
    rel = cents["base_release_id"]
    out_rel = next(r for r in DATA["releases"] if r["proposal_id"] == cents["proposal_id"])

    def step(n, title):
        return (f'<div class=step><span class=num>{n}</span>{E(title)}</div>')

    body = f"""
<div class=wrap>
 <div class=cols>
  <div class=col>
   {step(1, "An agent can't settle it")}
   <div class="term c1">
    <div class=bar><span class=dot style="background:#ff5f57"></span><span class=dot style="background:#febc2e"></span><span class=dot style="background:#28c840"></span><span class=t>claude · practice task P1</span></div>
    <div class=tb>
     <div class=prompt><span class=ok>&gt;</span> {E(p1['question'])}</div>
     <div class=call><span class=ok>●</span> <b>vannus</b> · report_gap</div>
     <div class=quote>“{E(gap['text'])}”</div>
     <div class=ans>recorded answer <b class=mono>{fmt(p1['answer'])}</b> <span class="pill bad">✗ expected {fmt(p1['expected'])}</span></div>
    </div>
   </div>
  </div>
  <div class=arrow>→</div>
  <div class=col>
   {step(2, "A person answers once")}
   <div class="card c2">
    <div class=row1><span class="pill n">gap answered · domain owner (emulated)</span></div>
    <div class=fact><span class=mono>sales.deposits.amount</span><span class=eq>unit =</span><span class="mono ok big">cents</span></div>
    <div class=sub>Gate: replay on a private candidate channel</div>
    <table class=rp>
     <tr><td class=mono>P1</td><td class=mono>{fmt(rep['P1']['baseline']['value'])} → <b class=ok>{fmt(rep['P1']['candidate']['value'])}</b></td><td><span class="pill ok">fixed</span></td></tr>
     <tr><td class=mono>P2–P7</td><td class=muted>{len(unchanged)} practice tasks</td><td><span class="pill n">unchanged</span></td></tr>
     <tr><td class=mono>C1</td><td class=mono>{fmt(rep['C1']['baseline']['value'])} → {fmt(rep['C1']['candidate']['value'])}</td><td><span class="pill n">control held</span></td></tr>
     <tr><td class=mono>C2</td><td class=mono>{fmt(rep['C2']['baseline']['value'])} → {fmt(rep['C2']['candidate']['value'])}</td><td><span class="pill n">control held</span></td></tr>
    </table>
    <div class=foot>approved on digest <span class=mono>{cents['digest'][:10]}…</span><br>released as <b class=mono>{out_rel['release_id']}</b> · commit <span class=mono>{out_rel['commit']}</span></div>
   </div>
  </div>
  <div class=arrow>→</div>
  <div class=col>
   {step(3, "Every later agent gets it right")}
   <div class="card c3">
    <div class=row1><span class="pill n">held-out task H1 · new sessions</span></div>
    <div class=q>“{E(h1['question'])}”</div>
    <div class=ba>
     <div class=lab>before · <span class=mono>rel-0000</span></div><div class=val><b class="mono bad">{fmt(before[0]['answer'])}</b> {marks([r['passed'] for r in before], t)}</div>
     <div class=lab>after · <span class=mono>{out_rel['release_id']}</span></div><div class=val><b class="mono ok">{fmt(after[0]['answer'])}</b> {marks([r['passed'] for r in after], t)}</div>
    </div>
    <div class=cite>“…{E(DATA['agent_reply_quote'])}”<span>the agent's reply, answers arm</span></div>
   </div>
  </div>
 </div>
 <div class=band>
  <div class=bt>Run 1C · 30 held-out Claude Code sessions per arm · filled = passed</div>
  <div class=arms>
   <div class=arm><div class=ah><span class=an>Baseline · no facts</span><b class=mono>{sum(totals['baseline'])}/30</b></div><div class=dots>{marks(totals['baseline'], t, 11)}</div></div>
   <div class=sp></div>
   <div class=arm><div class=ah><span class=an>Claims · what agents wrote down</span><b class=mono>{sum(totals['claims'])}/30</b></div><div class=dots>{marks(totals['claims'], t, 11)}</div></div>
   <div class=sp></div>
   <div class=arm><div class=ah><span class=an>Answers · five answered gaps</span><b class="mono ok">{sum(totals['answers'])}/30</b></div><div class=dots>{marks(totals['answers'], t, 11)}</div></div>
  </div>
  <div class=bn>Claude Sonnet 5.5 · synthetic estate with six traps · an upper bound: the answers came from an emulated domain owner</div>
 </div>
</div>"""
    extra = f"""
.wrap{{padding:34px 44px 0}}
.cols{{display:flex;align-items:stretch;gap:0}}
.col{{width:362px;display:flex;flex-direction:column}}
.arrow{{width:34px;display:flex;align-items:center;justify-content:center;font:26px {SANS};color:{t['faint']};padding-top:40px}}
.step{{font:600 15px {SANS};color:{t['ink']};margin-bottom:12px;display:flex;align-items:center;gap:10px}}
.num{{width:24px;height:24px;border-radius:50%;background:{t['accent']};color:{t['card']};display:inline-flex;align-items:center;justify-content:center;font:700 13px {SANS}}}
.term,.card{{flex:1}}
.tb{{padding:16px 18px;font:13.5px/1.5 {MONO}}}
.prompt{{color:{t['term_ink']};margin-bottom:12px}}
.call{{color:{t['term_ink']}}}
.quote{{margin:6px 0 14px 14px;padding-left:12px;border-left:2px solid rgba(255,255,255,.15);color:{t['term_muted']};font-size:13px}}
.ans{{color:{t['term_ink']};display:flex;align-items:center;gap:10px;flex-wrap:wrap}}
.ans b{{font-size:18px}}
.c2,.c3{{padding:16px 18px}}
.fact{{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin:14px 0 14px;padding:12px 14px;background:{t['soft']};border-radius:10px;font-size:15px}}
.fact .eq{{color:{t['muted']}}} .big{{font-size:20px;font-weight:700}}
.sub{{font:600 12.5px {SANS};color:{t['muted']};text-transform:uppercase;letter-spacing:.05em;margin-bottom:6px}}
.rp{{width:100%;border-collapse:collapse;font-size:14px}}
.rp td{{padding:6px 0;border-bottom:1px solid {t['line']}}}
.rp td:last-child{{text-align:right}}
.foot{{margin-top:12px;font-size:13px;color:{t['muted']};line-height:1.6}}
.q{{margin:14px 0 16px;font-size:16px;line-height:1.45}}
.ba{{display:grid;grid-template-columns:auto 1fr;gap:10px 14px;align-items:center;padding:12px 14px;background:{t['soft']};border-radius:10px}}
.lab{{font-size:13px;color:{t['muted']}}}
.val{{display:flex;align-items:center;gap:10px}} .val b{{font-size:22px;min-width:64px}}
.cite{{margin-top:16px;font-size:14px;font-style:italic;line-height:1.5;color:{t['ink']}}}
.cite span{{display:block;font-style:normal;font-size:12px;color:{t['muted']};margin-top:4px}}
.band{{margin-top:24px;padding:16px 0 0;border-top:1px solid {t['line']}}}
.bt{{font:600 14px {SANS};margin-bottom:12px}}
.arms{{display:flex}} .sp{{width:34px}}
.arm{{width:362px}}
.ah{{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:8px}}
.an{{font-size:13px;color:{t['muted']}}}
.ah b{{font-size:18px}}
.dots{{display:grid;grid-template-columns:repeat(15,1fr);row-gap:7px;width:100%}}
.dots span{{margin:0!important}}
.bn{{margin-top:12px;font-size:12.5px;color:{t['muted']}}}
"""
    return page(t, 1280, 640, body, extra)


# ---------------------------------------------------------------- look inside

def look_frame(t: dict, title: str, body: str, extra: str = "", dark_term: bool = False) -> str:
    cls = "term" if dark_term else "card"
    head = (f'<div class=bar><span class=dot style="background:#ff5f57"></span><span class=dot style="background:#febc2e"></span>'
            f'<span class=dot style="background:#28c840"></span><span class=t>{E(title)}</span></div>') if dark_term else \
           f'<div class=ht>{E(title)}</div>'
    return page(t, 640, 440, f'<div class=pad><div class="{cls} frame">{head}<div class=fb>{body}</div></div></div>',
                f""".pad{{padding:16px}} .frame{{height:408px;overflow:hidden;box-shadow:none}}
.ht{{padding:13px 18px;border-bottom:1px solid {t['line']};font:600 17px {SANS}}}
.fb{{padding:12px 18px}} .bar{{padding:11px 14px}} .bar .t{{font-size:14px}}""" + extra)


def look_gaps(t: dict) -> str:
    items = []
    gaps = sorted(DATA["gaps"], key=lambda g: (g["subject"] != "column:estate.sales.deposits.amount", g["signal_id"]))
    for g in [g for g in gaps if not g["subject"].startswith("metric:reportable")][:4]:
        subj = g["subject"].split(":", 1)[1].replace("estate.", "")
        text = g["text"]
        items.append(f'<div class=g><span class="pill n mono">{E(subj)}</span><div>{E(text)}</div></div>')
    return look_frame(t, "report_gap · run 1C practice sessions", "".join(items),
                      f""".g{{padding:8px 0;border-bottom:1px solid {t['line']};font-size:16px;line-height:1.35}}
.g:last-child{{border:0}} .g div{{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}} .g .pill{{font-size:13.5px;margin-bottom:4px;font-family:{MONO}}}""")


def look_gate(t: dict) -> str:
    rep = DATA["cents"]["replay"]
    rows = []
    for task in sorted(rep, key=lambda k: (k[0] != "P", k)):
        b, c = rep[task]["baseline"], rep[task]["candidate"]
        kind = "control" if task.startswith("C") else "practice"
        if b["value"] != c["value"]:
            verdict = '<span class="pill ok">fail → pass</span>'
        elif kind == "control":
            verdict = '<span class="pill n">control held</span>'
        else:
            verdict = f'<span class="pill n">unchanged · {"pass" if c["passed"] else "fail"}</span>'
        hi = ' class=hi' if b["value"] != c["value"] else ""
        rows.append(f'<tr{hi}><td class=mono>{task}</td><td class="mono r">{fmt(b["value"])}</td>'
                    f'<td class="mono r">{fmt(c["value"])}</td><td class=r>{verdict}</td></tr>')
    cents = DATA["cents"]
    body = (f'<div class=lead><span class=mono>deposits.amount · unit = cents</span> on '
            f'<span class=mono>{cents["base_release_id"]}</span> vs its candidate</div>'
            f'<table><tr><th>task</th><th class=r>base</th><th class=r>candidate</th><th></th></tr>{"".join(rows)}</table>'
            f'<div class=res>gate passed · approved on digest <span class=mono>{cents["digest"][:10]}…</span></div>')
    return look_frame(t, "The gate's replay of one fact", body,
                      f""".lead{{font-size:15px;color:{t['muted']};margin-bottom:4px}}
table{{width:100%;border-collapse:collapse;font-size:15px}} th{{text-align:left;font:600 12.5px {SANS};color:{t['muted']};text-transform:uppercase;letter-spacing:.05em;padding:4px 6px}}
td{{padding:2.5px 6px;border-bottom:1px solid {t['line']}}} .r{{text-align:right}} tr.hi td{{background:{t['accent_soft']}}}
.res{{margin-top:8px;font-size:14.5px;color:{t['muted']}}}""")


def look_release(t: dict) -> str:
    log = "".join(
        f'<div><span class=y>{r["commit"]}</span> release {r["release_id"]}: '
        f'{"genesis" if r["kind"] == "genesis" else "publish " + r["proposal_id"]}</div>'
        for r in list(reversed(DATA["releases"]))[:4]) + '<div class=dim>…</div>'
    f = DATA["cents"]["fact"]
    ev = f["evidence"][0]
    js = E("{\n" + "\n".join([
        f'  "about": ["{f["about"][0]}"],',
        f'  "predicate": "{f["predicate"]}",',
        f'  "value": "{f["value"]}",',
        f'  "evidence": [{{"source_system": "{ev["source_system"]}",',
        f'                "source_ref": "{ev["source_ref"]}"}}]',
    ]) + "\n}")
    body = (f'<div class=cmd>$ git log --oneline</div><div class=out>{log}</div>'
            f'<div class=cmd>$ cat facts/{f["fact_id"].split(":")[1]}.json</div><pre class=out>{js}</pre>')
    return look_frame(t, "knowledge repository, run 1C", body,
                      f""".fb{{font:15px/1.5 {MONO}}} .dim{{color:{t['term_muted']}}} .cmd{{color:{t['accent']};margin:2px 0 4px}}
.out{{color:{t['term_ink']};margin-bottom:10px;white-space:pre-wrap;font:15px/1.45 {MONO}}} .y{{color:#e3b341}}""", dark_term=True)


def look_demo(t: dict) -> str:
    lines = [
        ("ok", "behaviour 7: the gate replays with controls"),
        ("ok", "behaviour 8: the gate rejects a harmful candidate"),
        ("ok", "behaviour 10: approval binds to the digest"),
        ("ok", "behaviour 11: publish changes the next task"),
        ("ok", "behaviour 16: rollback restores"),
        ("ok", "behaviour 18: change makes facts stale"),
    ]
    out = "".join(f'<div><span class=k>[ok]</span> {E(s)}</div>' for _, s in lines)
    body = (f'<div class=cmd>$ uv run vannus demo</div><div class=dim>== Setup</div>'
            f'<div class=dim>…</div>'
            f'{out}<div class=dim>…</div><div class=dim>Evidence written to docs/EVIDENCE.md</div>'
            f'<div class=fin>17 of 17 behaviours hold.</div>')
    return look_frame(t, "vannus demo · offline", body,
                      f""".fb{{font:16px/1.6 {MONO};color:{t['term_ink']}}} .cmd{{color:{t['accent']}}} .k{{color:{t['accent']}}}
.dim{{color:{t['term_muted']}}} .fin{{margin-top:6px;font-weight:700;color:{t['accent']}}}""", dark_term=True)


# ---------------------------------------------------------------- SVGs

def svg_text(x, y, s, size, fill, weight=400, anchor="start", family=SANS):
    return (f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" font-weight="{weight}" '
            f'text-anchor="{anchor}" fill="{fill}">{E(s)}</text>')


def sessions_svg(t: dict) -> str:
    W, H = 960, 470
    arms = [("baseline", "Baseline", "rel-0000, no facts"), ("claims", "Claims", "what agents wrote down"),
            ("answers", "Answers", "rel-0005, five answered gaps")]
    tasks = list(DATA["sessions"])
    x0, y0, cw, rh = 96, 118, 230, 30
    p = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-labelledby="t d">',
         '<title id="t">Run 1C: every held-out session</title>',
         '<desc id="d">Ten held-out tasks, three sessions each, in three arms. Baseline passed 1 of 30, claims 0 of 30, '
         'answers 24 of 30. Eight tasks moved from fail to pass by majority.</desc>',
         f'<rect width="{W}" height="{H}" rx="14" fill="{t["bg"]}"/>',
         svg_text(32, 44, "Every held-out session of run 1C", 21, t["ink"], 700),
         svg_text(32, 70, "Claude Sonnet 5.5 · 10 tasks × 3 sessions per arm · filled = passed · docs/RUN-1C.md", 14, t["muted"])]
    for i, (key, name, sub) in enumerate(arms):
        cx = x0 + i * cw
        tot = sum(r["passed"] for rows in DATA["sessions"].values() for r in rows if r["arm"] == key)
        col = t["accent"] if key == "answers" else t["ink"]
        p.append(svg_text(cx + 8, 100, f"{name}  {tot}/30", 15, col, 700, family=SANS))
        p.append(svg_text(cx + 8, 116 - 30 + 44 + 0, "", 1, col))
        p.append(svg_text(cx + 8 + 0, H - 22, sub, 12.5, t["muted"]))
    p.append(svg_text(x0 + 3 * cw + 6, 100, "moved", 15, t["ink"], 700))
    for j, task in enumerate(tasks):
        y = y0 + 14 + j * rh
        p.append(svg_text(32, y + 5, task, 14, t["muted"], 600, family=MONO))
        rows = DATA["sessions"][task]
        for i, (key, _, _) in enumerate(arms):
            cx = x0 + i * cw + 18
            for k, r in enumerate([r for r in rows if r["arm"] == key]):
                x = cx + k * 26
                if r["passed"]:
                    p.append(f'<circle cx="{x}" cy="{y}" r="8.5" fill="{t["accent"]}"/>')
                else:
                    p.append(f'<circle cx="{x}" cy="{y}" r="7.5" fill="none" stroke="{t["bad"]}" stroke-width="2" opacity=".8"/>')
            ans = [r for r in rows if r["arm"] == key][0]["answer"]
            p.append(svg_text(cx + 84, y + 5, fmt(ans), 13, t["muted"], family=MONO))
        b = sum(r["passed"] for r in rows if r["arm"] == "baseline")
        a = sum(r["passed"] for r in rows if r["arm"] == "answers")
        if b < 2 and a >= 2:
            p.append(svg_text(x0 + 3 * cw + 6, y + 5, "fail → pass", 13.5, t["accent"], 700))
        else:
            p.append(svg_text(x0 + 3 * cw + 6, y + 5, "—", 13.5, t["faint"]))
    for i in range(1, 3):
        x = x0 + i * cw - 4
        p.append(f'<line x1="{x}" y1="86" x2="{x}" y2="{y0 + len(tasks) * rh}" stroke="{t["line"]}"/>')
    p.append("</svg>")
    return "".join(p)


def loop_svg(t: dict) -> str:
    W, H = 1280, 470
    a = t["accent"]
    p = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-labelledby="t d">',
         '<title id="t">How Vannus works</title>',
         '<desc id="d">Extract the estate into a typed graph; serve it to agents through four MCP tools; harvest their notes '
         'and gaps, redacted; turn them, and a person\'s answers, into signals; draft a proposal with a digest; gate it with '
         'checks and a replay with controls; approve that digest; release it as a Git commit, which the server then serves.</desc>',
         f'<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
         f'<path d="M0 0L10 5L0 10z" fill="{t["faint"]}"/></marker>'
         f'<marker id="aa" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
         f'<path d="M0 0L10 5L0 10z" fill="{a}"/></marker></defs>',
         f'<rect width="{W}" height="{H}" rx="14" fill="{t["bg"]}"/>']

    def node(x, y, w, n, title, sub, hi=False):
        fill = t["accent_soft"] if hi else t["card"]
        stroke = a if hi else t["line"]
        out = [f'<rect x="{x}" y="{y}" width="{w}" height="104" rx="14" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>',
               f'<circle cx="{x + 24}" cy="{y + 26}" r="12" fill="{a}"/>',
               svg_text(x + 24, y + 31, str(n), 13, t["card"], 700, "middle"),
               svg_text(x + 46, y + 32, title, 17, t["ink"], 700)]
        for i, line in enumerate(sub):
            out.append(svg_text(x + 18, y + 60 + i * 20, line, 13.5, t["muted"]))
        return "".join(out)

    top = [(1, "Extract", ["catalog, metrics, Git, SQL", "→ a typed graph"]),
           (2, "Serve", ["4 MCP tools; identity", "from the token"]),
           (3, "Agent works", ["Claude Code reads facts,", "reports what it can't settle"]),
           (4, "Harvest", ["notes, gaps, receipts,", "usage counts; all redacted"])]
    bot = [(5, "Signal", ["corrections, claims, and", "a person's answer to a gap"]),
           (6, "Propose", ["a frozen bundle with", "a SHA-256 digest"]),
           (7, "Gate", ["checks, then a replay", "with control tasks"]),
           (8, "Approve", ["a person approves", "that exact digest"]),
           (9, "Release", ["a Git commit; rollback,", "stop and verify"])]
    tw, gap = 262, 40
    tx = (W - (4 * tw + 3 * gap)) // 2
    for i, (n, ti, sub) in enumerate(top):
        x = tx + i * (tw + gap)
        p.append(node(x, 46, tw, n, ti, sub, hi=n == 3))
        if i < 3:
            p.append(f'<line x1="{x + tw + 4}" y1="98" x2="{x + tw + gap - 4}" y2="98" stroke="{t["faint"]}" stroke-width="2" marker-end="url(#ar)"/>')
    bw, bgap = 214, 28
    bx = (W - (5 * bw + 4 * bgap)) // 2
    for i, (n, ti, sub) in enumerate(reversed(bot)):
        x = bx + i * (bw + bgap)
        p.append(node(x, 290, bw, n, ti, sub, hi=n in (7, 8)))
        if i < 4:
            p.append(f'<line x1="{x + bw + bgap - 4}" y1="342" x2="{x + bw + 4}" y2="342" stroke="{t["faint"]}" stroke-width="2" marker-end="url(#ar)"/>')
    # harvest (top right) down to signal (bottom right)
    hx = tx + 3 * (tw + gap) + tw // 2
    sx = bx + 4 * (bw + bgap) + bw // 2
    p.append(f'<path d="M{hx} 152 L{hx} 218 L{sx} 218 L{sx} 284" fill="none" stroke="{t["faint"]}" stroke-width="2" stroke-linejoin="round" marker-end="url(#ar)"/>')
    # release (bottom left) back up to serve (top, second)
    rx = bx + bw // 2
    sv = tx + (tw + gap) + tw // 2
    p.append(f'<path d="M{rx} 288 L{rx} 218 L{sv} 218 L{sv} 156" fill="none" stroke="{a}" stroke-width="2.5" stroke-linejoin="round" marker-end="url(#aa)"/>')
    p.append(svg_text(rx + 12, 208, "the stable channel serves the new release", 13.5, a, 600))
    p.append(svg_text(sx - 12, 246, "a person's answer to a gap enters here", 13.5, t["muted"], 400, "end"))
    p.append(svg_text(W // 2, H - 22, "Nothing reaches an agent until it has passed the gate and been approved on its digest; "
                                     "a stale fact stops being served at once.", 13.5, t["muted"], 400, "middle"))
    p.append("</svg>")
    return "".join(p)


def lockup_svg(t: dict) -> str:
    a, ink, m = t["accent"], t["ink"], t["faint"]
    # A winnowing basket (vannus): grain falls back in, chaff blows away.
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="320" height="96" viewBox="0 0 320 96" role="img" aria-label="Vannus">'
            f'<path d="M8 50 Q46 100 84 50 Z" fill="{a}" fill-opacity="0.16" stroke="{a}" stroke-width="3.2" stroke-linejoin="round"/>'
            f'<path d="M24 52 Q46 80 68 52 M16 51 Q46 90 76 51" fill="none" stroke="{a}" stroke-width="1.6" opacity=".7"/>'
            f'<circle cx="32" cy="36" r="4" fill="{a}"/><circle cx="46" cy="27" r="4" fill="{a}"/><circle cx="58" cy="37" r="4" fill="{a}"/>'
            f'<path d="M72 24 l9 -5 M84 33 l10 -4 M78 12 l8 -6" stroke="{m}" stroke-width="2.4" stroke-linecap="round"/>'
            f'<text x="112" y="68" font-family="{SANS}" font-size="52" font-weight="600" letter-spacing="-0.5" fill="{ink}">vannus</text></svg>')


# ---------------------------------------------------------------- render

def browser() -> str:
    for c in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              shutil.which("chromium") or "", shutil.which("google-chrome") or ""):
        if c and Path(c).exists():
            return c
    raise SystemExit("needs Microsoft Edge or Chrome")


def raster(doc: str, w: int, h: int, out: Path, png_copy: Path | None = None) -> None:
    from PIL import Image

    with tempfile.TemporaryDirectory() as tmp:
        src, png = Path(tmp) / "p.html", Path(tmp) / "p.png"
        src.write_text(doc, encoding="utf-8")
        subprocess.run([browser(), "--headless", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=2",
                        f"--window-size={w},{h}", f"--screenshot={png}", src.as_uri()],
                       check=True, capture_output=True)
        im = Image.open(png).convert("RGB")
        im.save(out, "WEBP", quality=90, method=6)
        if png_copy:  # the social preview: the light hero at 1280 x 640
            im.resize((w, h), Image.LANCZOS).save(png_copy, "PNG", optimize=True)


def main() -> None:
    for name, t in THEMES.items():
        raster(hero(t), 1280, 640, ROOT / f"docs/brand/hero-{name}.webp",
               ROOT / "docs/brand/social-preview.png" if name == "light" else None)
        for key, fn in (("gaps", look_gaps), ("gate", look_gate), ("release", look_release), ("demo", look_demo)):
            raster(fn(t), 640, 440, ROOT / f"docs/img/look-{key}-{name}.webp")
        (ROOT / f"docs/img/sessions-{name}.svg").write_text(sessions_svg(t), encoding="utf-8", newline="\n")
        (ROOT / f"docs/img/loop-{name}.svg").write_text(loop_svg(t), encoding="utf-8", newline="\n")
        (ROOT / f"docs/brand/lockup-{name}.svg").write_text(lockup_svg(t), encoding="utf-8", newline="\n")
    print("done")


if __name__ == "__main__":
    main()
