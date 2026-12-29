"""Turns a report into one self-contained HTML page. It loads nothing from the internet."""
from html import escape as e

LABEL = {"on_time": "On time", "late": "Late", "missing": "Missing", "failed": "Failed", "waiting": "Waiting", "unknown": "Unknown"}
ORDER = ["missing", "failed", "unknown", "late", "waiting", "on_time"]
STAGES = (("fetch", "Fetch"), ("process", "Process"), ("push", "Push"))
CSS = """
:root{color-scheme:light dark;--bg:light-dark(#fff,#120d0b);--ink:light-dark(#111,#f6efec);--dim:light-dark(#595959,#b5aaa5);--line:light-dark(#d9d9d9,#3d322d);--soft:light-dark(#f2f2f2,#241c18)}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 "Segoe UI",system-ui,sans-serif}
.w{max-width:1160px;margin:auto;padding:0 18px}header{background:#ff4a1c;color:#140500;padding:26px 0 28px}
h1{font-size:clamp(34px,7vw,56px);line-height:1.02;margin:10px 0 14px;font-weight:800;letter-spacing:-.02em;max-width:16ch}h2{font-size:26px;margin:38px 0 12px;line-height:1.1}
header p{margin:0 0 6px;max-width:64ch}.big{font-size:18px}.small{font-size:14px}
.src{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:3px;margin-top:22px}.src div{background:#140500;color:#fff;padding:12px 14px}.src b{display:block}.src .good{background:#ffd9cd;color:#140500}
.tag{display:inline-block;padding:2px 9px;font-size:14px;font-weight:700;border:2px solid transparent;white-space:nowrap}
.missing{background:#ff4a1c;color:#140500}.failed{background:light-dark(#111,#f6efec);color:light-dark(#fff,#120d0b)}.late{background:#ffc233;color:#221600}.unknown{border-color:currentColor;border-style:dashed}.waiting{border-color:var(--line);color:var(--dim)}.on_time,.ok{background:var(--soft)}
.prob{border-top:2px solid var(--ink);padding:16px 0 20px;display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.6fr);gap:6px 32px}.prob h3{margin:8px 0 2px;font-size:19px;overflow-wrap:anywhere}.prob p{margin:0 0 9px}.dim{color:var(--dim);font-size:14px}
.row{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,2fr) 92px;gap:16px;align-items:center;border-top:1px solid var(--line);padding:11px 0}.row b{overflow-wrap:anywhere}
.pipe{display:grid;grid-template-columns:repeat(3,1fr);gap:3px}.pipe span{padding:6px 9px;font-size:14px;line-height:1.25}.pipe .pending{outline:1px dashed var(--line);outline-offset:-1px;color:var(--dim)}
footer{padding:26px 0 44px}@media(max-width:680px){.prob{grid-template-columns:1fr}.row{grid-template-columns:minmax(0,1fr) auto;gap:8px}.pipe{grid-column:1/-1;grid-row:2}}
"""


def render(rep, sample=False, refresh=None, live=None):
    """live = {"stale_after": seconds, "generated": epoch seconds, "note": text, "alerts": [...]}"""
    files = sorted(rep["files"], key=lambda f: (ORDER.index(f["status"]), f["due"]))
    bad = [f for f in files if f.get("reason")]
    by = lambda w: "Standard explanation (AI not used)" if w == "standard" else f"Explained by {w}"
    title = f"{len(bad)} of {len(files)} files need attention" if bad else "No problems found so far"
    h = ['<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>File transfer status</title>',
         '<meta name="claude:search" content="Status page for daily file transfers. Shows late, missing and failed files by source, the stage that broke (fetch, process or push), the likely reason and the next step.">',
         '<meta name="viewport" content="width=device-width,initial-scale=1">', f'<meta http-equiv="refresh" content="{int(refresh)}">' if refresh else "",
         f"<style>{CSS}</style></head><body><header><div class=w>",
         f"<div>File transfer status, {e(rep['day'])}, checked at {e(rep['now'][11:16])}{e(live["note"]) if live else ""}</div><h1>{title}</h1>",
         f'<p class=big>{e(rep["summary"])}</p><p class=small>{"Summary counted by rules (AI not used)" if rep["summary_by"] == "standard" else "Summary by " + e(rep["summary_by"])}{". Sample data" if sample else ""}</p>']
    if live:
        h.append(f'<p id=stop hidden><b>This page has stopped updating. Check that the monitor is running.</b></p>'
                 f'<script>setInterval(()=>{{document.getElementById("stop").hidden=Date.now()/1000-{live["generated"]:.0f}<{live["stale_after"]}}},1000)</script>')
    if not rep["s3_ok"]:
        h.append("<p><b>S3 could not be read, so statuses are unknown.</b></p>")
    if not rep["logs_ok"]:
        h.append("<p><b>Elastic logs are not up to date, so some statuses are unknown.</b></p>")
    h.append("<div class=src>")
    for s in dict.fromkeys(f["source"] for f in rep["files"]):
        mine = [f for f in files if f["source"] == s]
        n = [f for f in mine if f in bad]
        worst = f"{len(n)} of {len(mine)} with problems" if n else ("Waiting" if any(f["status"] == "waiting" for f in mine) else "All on time")
        h.append(f'<div class="{"" if n else "good"}"><b>{e(s)}</b>{worst}</div>')
    h.append("</div></div></header><main class=w>")
    if bad:
        h.append("<h2>What to fix</h2>")
    for f in bad:
        h.append(f'<section class=prob><div><span class="tag {f["status"]}">{LABEL[f["status"]]}</span> at {f["stage"]}<h3>{e(f["file"])}</h3>'
                 f'<div class=dim>{e(f["source"])} to {e(f["destination"])}<br>Due {e(f["due"])}. Owner: {e(f["owner"])}</div></div>'
                 f'<div><p><b>Likely reason:</b> {e(f["reason"])}</p><p><b>Next step:</b> {e(f["next_step"])}</p>'
                 f'<div class=dim>Evidence: {e(". ".join(f["evidence"]))}.<br>{e(by(f["explained_by"]))}</div></div></section>')
    if live and live["alerts"]:
        h.append("<h2>Latest alerts</h2>" + "".join(f'<div class=row style="grid-template-columns:52px 1fr"><b>{e(a["time"])}</b><div>{e(a["text"])}</div></div>' for a in reversed(live["alerts"][-8:])))
    h.append("<h2>All files</h2>")
    for f in files:
        cells = ""
        for k, name in STAGES:
            s = f["stages"][k]
            text = s["time"] or ""
            if s["state"] not in ("ok", "pending"):
                text = (text + " " + LABEL[s["state"]].lower()).strip()
            cells += f'<span class="{s["state"]}">{name}<br>{e(text) or "&ndash;"}</span>'
        h.append(f'<div class=row><div><b>{e(f["file"])}</b><div class=dim>{e(f["source"])}, due {e(f["due"])}</div></div><div class=pipe>{cells}</div><div><span class="tag {f["status"]}">{LABEL[f["status"]]}</span></div></div>')
    if rep["unexpected"]:
        h.append("<h2>Files we did not expect</h2><p>" + "<br>".join(e(k) for k in rep["unexpected"]) + "</p>")
    h.append("</main><footer class='w dim'>Rules decide every status. AI only explains it.</footer></body></html>")
    return "\n".join(x for x in h if x)
