"""Builds the status page. It loads nothing from the internet."""
from html import escape as e

LABEL = {"on_time": "On time", "late": "Late", "missing": "Missing", "failed": "Failed", "waiting": "Waiting", "unknown": "Unknown"}
ORDER = ["missing", "failed", "unknown", "late", "waiting", "on_time"]
STAGES = (("pull", "Pull"), ("process", "Process"), ("deliver", "Deliver"))
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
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
.group{border-left:6px solid #ff4a1c;padding-left:16px}ul.files{margin:4px 0;padding-left:18px;font-size:14px}
.demo{background:#140500;color:#fff;padding:10px 0}.demo .w{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.demo button,.demo select{font:600 14px "Segoe UI",system-ui,sans-serif;padding:7px 12px;border:1px solid #6b5148;background:#2a1a14;color:#fff;cursor:pointer;max-width:100%}.demo button.on{background:#ffd9cd;color:#140500}.demo button:disabled,.demo select:disabled{opacity:.5}
:focus-visible{outline:3px solid #ffc233;outline-offset:2px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px}th,td{text-align:left;padding:8px 14px 8px 0;border-top:1px solid var(--line);white-space:nowrap}th{color:var(--dim);font-weight:600}.warn{background:#140500;color:#fff;padding:8px 12px;font-weight:600}
.row{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,2fr) 92px;gap:16px;align-items:center;border-top:1px solid var(--line);padding:11px 0}.row b{overflow-wrap:anywhere}
.pipe{display:grid;grid-template-columns:repeat(3,1fr);gap:3px}.pipe span{padding:6px 9px;font-size:14px;line-height:1.25}.pipe .pending{outline:1px dashed var(--line);outline-offset:-1px;color:var(--dim)}
footer{padding:26px 0 44px}@media(max-width:680px){.prob{grid-template-columns:1fr}.row{grid-template-columns:minmax(0,1fr) auto;gap:8px}.pipe{grid-column:1/-1;grid-row:2}}
"""


def render_day(rep, alerts, ai_waiting, ai_error):
    files = sorted(rep["files"], key=lambda f: (ORDER.index(f["status"]), f["usual"]))
    problems = rep["problems"]
    bad = sum(len(p["files"]) for p in problems)
    title = f"{bad} of {len(files)} files need attention" if bad else "No problems found so far"
    h = [f"<header><div class=w><div>File transfer status, {e(rep['day'])}, checked at {e(rep['now'][11:16])}</div><h1>{title}</h1>",
         f"<p class=big>{e(rep['counts'])}</p>"]
    if rep["summary"]:
        h.append(f"<p class=big>{e(rep['summary'])}</p><p class=small>Numbers counted by rules. Summary written by {e(rep['summary_by'])}</p>")
    elif problems and ai_error:
        h.append("<p class=small>The AI is not available, so standard explanations are shown.</p>")
    elif problems and ai_waiting:
        h.append("<p class=small>The AI is writing its explanation. Standard text is shown until then.</p>")
    if not rep["elastic_ok"]:
        h.append("<p class=warn>Elastic could not be read, so file statuses are unknown.</p>")
    h.append("<div class=src>")
    for s in sorted({f["source"] for f in files}):
        mine = [f for f in files if f["source"] == s]
        n = sum(f["status"] in ("missing", "failed", "late", "unknown") for f in mine)
        text = f"{n} of {len(mine)} with problems" if n else ("Waiting" if any(f["status"] == "waiting" for f in mine) else "All on time")
        h.append(f'<div class="{"" if n else "good"}"><b>{e(s)}</b>{text}</div>')
    h.append("</div></div></header><div class=w>")
    if problems:
        h.append("<h2>What to fix</h2>")
    for p in problems:
        many = len(p["files"]) > 1
        name = f"{len(p['files'])} files, one common cause" if many else p["files"][0]
        listed = "<ul class=files>" + "".join(f"<li>{e(x)}</li>" for x in p["files"]) + "</ul>" if many else ""
        by = "Standard explanation" if p["explained_by"] == "standard" else f"Explained by {p['explained_by']}"
        h.append(f'<section class="prob{" group" if many else ""}"><div><span class="tag {p["status"]}">{LABEL[p["status"]]}</span> at {p["stage"]}<h3>{e(name)}</h3>{listed}'
                 f'<div class=dim>{e(", ".join(p["sources"]))} to {e(p["destination"])}<br>Owner: {e(p["owner"])}</div></div>'
                 f'<div><p><b>Likely reason:</b> {e(p["reason"])}</p><p><b>Next step:</b> {e(p["next_step"])}</p>'
                 f'<div class=dim>Evidence: {e(". ".join(p["evidence"]))}.<br>{e(by)}</div></div></section>')
    if alerts:
        h.append("<h2>Latest alerts</h2>" + "".join(f'<div class=row style="grid-template-columns:52px 1fr"><b>{e(a["time"])}</b><div>{e(a["text"])}</div></div>' for a in reversed(alerts[-8:])))
    h.append("<h2>All files</h2>")
    for f in files:
        cells = ""
        for k, name in STAGES:
            s = f["stages"][k]
            text = s["time"] or ""
            if s["state"] not in ("ok", "pending"):
                text = (text + " " + LABEL[s["state"]].lower()).strip()
            cells += f'<span class="{s["state"]}">{name}<br>{e(text) or "&ndash;"}</span>'
        info = f"{f['source']}, usually {f['usual']}, by {f['expected_by']}" + (" (still learning)" if f["learning"] else "")
        uid = f"<br>ID {e(f['uuid'][:8])}" if f["uuid"] else ""
        h.append(f'<div class=row><div><b>{e(f["file"])}</b><div class=dim>{e(info)}{uid}</div></div><div class=pipe>{cells}</div><div><span class="tag {f["status"]}">{LABEL[f["status"]]}</span></div></div>')
    if rep["unexpected"]:
        h.append("<h2>Files we have not seen before</h2><p>" + "<br>".join(e(k) for k in rep["unexpected"]) + "</p>")
    return "".join(h) + "</div>"


def render_learned(rules, history_days):
    def days(r):
        d = r["days"]
        return "Every day" if len(d) == 7 else "Mon to Fri" if d == [0, 1, 2, 3, 4] else ", ".join(DAYS[x] for x in d) or "Not clear yet"
    rows = "".join(
        f"<tr><td><b>{e(r['type'])}</b><br><span class=dim>{e(r['source'])}</span></td><td>{days(r)}</td><td>{r['usual_arrival']}</td><td>{r['expected_by']}</td><td>{r['alert_after']}</td>"
        f"<td>{r['usual_kb']:,} KB</td><td>{r['process_usual_min']} min</td><td>{r['deliver_usual_min']} min</td>"
        f"<td>{'Set by a person' if r['corrected'] else str(r['days_seen']) + ' days' if r['ready'] else 'Still learning (' + str(r['days_seen']) + ' days)'}</td></tr>" for r in rules)
    return (f"<h2>What the tracker learned</h2><p>Worked out from the last {history_days} days of events in Elastic. Nobody typed in these times. "
            "New file types are not reported as missing or late until there is enough history.</p><div class=scroll><table><tr><th>File</th><th>Days</th><th>Usually arrives</th><th>95% here by</th>"
            f"<th>Alert after</th><th>Usual size</th><th>Processing</th><th>Delivery</th><th>Based on</th></tr>{rows}</table></div>")


PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>File transfer status</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>""" + CSS + """[hidden]{display:none!important}</style></head><body>
<div class=demo id=demo hidden><div class=w><b>Demo, fake data:</b><span id=cases></span>
<button id=play>Play the day live</button><select id=file aria-label="File to remove"></select><button id=remove>Remove this file</button><span id=msg role=status></span></div></div>
<p class=warn id=stop hidden>This page has stopped updating. Check that the tracker is running.</p>
<div id=day><p class=w>Starting...</p></div><main class=w id=learned></main>
<footer class="w dim">Rules and learned limits decide every status. The AI only explains it.</footer>
<script>
const $=id=>document.getElementById(id);let last={},busy=false,ok=Date.now();
function put(id,html){if(last[id]!==html){last[id]=html;$(id).innerHTML=html}}
async function load(){try{const r=await(await fetch("/api/page",{cache:"no-store"})).json();ok=Date.now();
 if(r.ready){put("day",r.day);put("learned",r.learned)}
 if(r.demo){$("demo").hidden=false;const d=r.demo;
  if(!$("cases").children.length)for(const c of d.cases){const b=document.createElement("button");b.textContent=c.label;b.title=c.about;b.dataset.c=c.id;b.onclick=()=>act({action:"load",name:c.id});$("cases").append(b," ")}
  for(const b of $("cases").children){b.classList.toggle("on",b.dataset.c===d.name);b.setAttribute("aria-pressed",b.dataset.c===d.name)}
  $("play").textContent=d.playing?"Playing...":"Play the day live";
  const key=(r.files||[]).join();if(last.f!==key&&document.activeElement!==$("file")){last.f=key;const v=$("file").value;$("file").replaceChildren(...r.files.map(f=>new Option(f,f)));if(r.files.includes(v))$("file").value=v}
  if(!busy)$("msg").textContent=d.note||""}
}catch(e){}$("stop").hidden=Date.now()-ok<10000}
async function act(body){if(busy)return;busy=true;$("msg").textContent="Working...";for(const b of document.querySelectorAll(".demo button"))b.disabled=true;let err="";
 try{const r=await fetch("/api/demo",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});if(!r.ok)err=(await r.json()).error}catch(e){err="The tracker did not answer."}
 for(const b of document.querySelectorAll(".demo button"))b.disabled=false;await load();busy=false;if(err)$("msg").textContent=err}
$("play").onclick=()=>act({action:"play"});$("remove").onclick=()=>$("file").value&&act({action:"remove",file:$("file").value});
load();setInterval(load,1500);
</script></body></html>"""
