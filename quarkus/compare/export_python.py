"""Runs the Python tracker on many fake days and saves its events and answers, so ParityTest can check that Java gives the same.
Run from the quarkus folder: python3 compare/export_python.py     (needs no Elastic and no AI; changes no Python file)"""
import gzip, json, random, sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent.parent
sys.path[:0] = [str(ROOT / "tracker"), str(ROOT / "demo")]
import demo_events as fake
import explain, sources
from checker import check_day
from learn_patterns import learn
from page import render_day, render_learned
from server import load_config

CFG, DAY, TZ = load_config(), date(2026, 12, 29), timezone(timedelta(hours=4))
read = lambda events: [sources.event(CFG["elastic"], e) for e in events]
at = lambda hhmm, day=DAY: datetime(day.year, day.month, day.day, int(hhmm[:2]), int(hhmm[3:]), tzinfo=TZ)
copy = lambda x: json.loads(json.dumps(x))

histories = []
for seed in range(6):
    raw = fake.make_history(DAY, seed=seed)
    histories.append({"seed": seed, "events": raw, "rules": learn(read(raw), 4)})
rules = histories[1]["rules"]  # seed 1 is the one the demo uses

days, scenarios = [], []


def add(name, raw, times, day=DAY, truth=None, html=False):
    days.append({"name": name, "events": raw})
    for t in times:
        rep = check_day(CFG, rules, day, at(t, day), None if raw is None else read(raw))
        s = {"day_index": len(days) - 1, "day": str(day), "time": t, "truth": truth, "report": copy(rep)}
        explain.add_texts(CFG, rep, {})
        s["texts"] = {"counts": rep["counts"], "problems": [[p["reason"], p["next_step"]] for p in rep["problems"]]}
        if html:
            s["html"] = render_day(rep, [{"time": "06:00", "text": "A <b> & 'c'"}], True, None)
        scenarios.append(s)


every_12 = [f"{m // 60:02d}:{m % 60:02d}" for m in range(300, 721, 12)]
for name in fake.CASES:
    add("case " + name, fake.make_case(name, DAY), every_12, html=True)
ids = [f.id for f in fake.FILES]
for i, fault in enumerate(fake.TRUTH):  # every fault on one file, on a whole source, and on everything
    f = ids[i % 14]
    add(f"{fault} on {f}", fake.make_day(DAY, {f: fault}, seed=i), ["08:00", "23:00"], html=True)
    add(f"{fault} on Warehouse", fake.make_day(DAY, {x: fault for x in fake.WAREHOUSE}, seed=i), ["07:50", "23:00"])
    add(f"{fault} on all", fake.make_day(DAY, {x: fault for x in ids}, seed=i), ["09:00", "23:00"])
for seed in range(120):  # random mixes, random times, all weekdays
    rnd = random.Random(seed)
    faults = {f: rnd.choice(list(fake.TRUTH)) for f in ids if rnd.random() < rnd.choice((.1, .5, 1))}
    day = DAY - timedelta(days=seed % 7)
    stop = rnd.choice((None, None, "07:30", "08:21"))
    add(f"mix {seed}", fake.make_day(day, faults, seed=seed, processor_stops=stop), [f"{rnd.randrange(5, 23):02d}:{rnd.randrange(60):02d}", "23:30"], day,
        truth=None if stop else faults)
odd = fake.make_case("normal", DAY)
odd += [{**odd[0], "uuid": "new-1", "file": "in\\sub/NEW & odd <x>_20261229.csv"}, {**odd[0], "uuid": "new-2", "file": "OTHER_20261399.csv"},
        {**odd[0], "uuid": None}, {**odd[0], "uuid": "new-3", "stage": "archive"}, {**odd[0], "uuid": "x9", "bytes": None}]
add("odd events", odd, ["12:00", "23:00"], html=True)
add("no events", [], ["04:00", "06:10", "20:00"], html=True)
add("Elastic off", None, ["04:00", "20:00"], html=True)

out = Path(__file__).resolve().parent.parent / "src/test/resources/python-answers.json.gz"
data = {"histories": histories, "learned_html": render_learned(rules, 42), "truth": fake.TRUTH, "names": {f.id: f.name for f in fake.FILES}, "days": days, "scenarios": scenarios}
with gzip.GzipFile(out, "wb", mtime=0) as z:
    z.write(json.dumps(data).encode())
print(len(histories), "histories,", len(days), "days,", len(scenarios), "checks,", out.stat().st_size // 1024, "KB")
