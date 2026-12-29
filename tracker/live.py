"""Live monitoring: checks again and again, updates output/status.html and sends one alert per problem.

  python live.py            check every 5 minutes (time is in config.json)
  python live.py --demo     play a whole fake day quickly
  python live.py --once     one check, for Windows Task Scheduler
  add --no-ai to skip Ollama
Stop with Ctrl+C.
"""
import argparse, json, os, socket, sys, time, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from checker import PROBLEMS, check_day
from explain import explain, problem_key
from page import LABEL, render
from sources import read_all


def write(path, text):
    """Replace the file in one step, so a browser never sees half a page."""
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    for i in range(10):
        try:
            return os.replace(tmp, path)
        except PermissionError:  # Windows: the browser may be reading it at this moment
            time.sleep(.2)
    raise PermissionError(f"Could not update {path}")


def load_state(path, day):
    try:
        s = json.loads(path.read_text(encoding="utf-8"))
        if s["day"] == str(day):
            return s
    except (OSError, ValueError, KeyError):
        pass
    return {"day": str(day), "open": {}, "ai": {}, "alerts": []}


def find_changes(state, rep):
    """Compare with the last check. Returns [(id, new key or None if solved, alert text)]."""
    out = []
    broken = [n for n, ok in (("S3", rep["s3_ok"]), ("Elastic logs", rep["logs_ok"])) if not ok]
    was = state["open"].get("_system")
    if broken and was != broken:
        out.append(("_system", broken, f"MONITORING PROBLEM: {' and '.join(broken)} not available or out of date. File statuses may be unknown."))
    elif was and not broken:
        out.append(("_system", None, "SOLVED: S3 and Elastic logs are available again."))
    for f in rep["files"]:
        key, old = problem_key(f), state["open"].get(f["id"])
        # Unknown files are covered by the single system alert. Waiting means a retry is still running.
        if f["status"] in ("missing", "failed", "late") and key != old:
            out.append((f["id"], key, f"{LABEL[f['status']].upper()}: {f['file']} ({f['source']} to {f['destination']}) at {f['stage']}. {f['reason']} Next step: {f['next_step']}"))
        elif f["status"] == "on_time" and old:
            out.append((f["id"], None, f"SOLVED: {f['file']} reached {f['destination']} on time after a retry."))
    return out


def send(url, text):
    if not url:
        return
    req = urllib.request.Request(url, json.dumps({"text": text}).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15):
        pass


def check(cfg, day, now, use_ai, folder, live_note, every):
    folder.mkdir(exist_ok=True)
    state_file = folder / "state.json"
    state = load_state(state_file, day)
    s3, logs, errors = read_all(cfg, day)
    rep = check_day(cfg, day, now, s3, logs)
    for x in errors:
        print("  Could not read " + x, file=sys.stderr)
    explain(cfg, rep, PROBLEMS, use_ai, state["ai"])
    for fid, key, text in find_changes(state, rep):
        print(f"  {now:%H:%M}  {text}")
        try:
            send(cfg["live"]["webhook_url"], text)
        except OSError as e:  # not marked as sent, so the next check tries again
            print(f"  Alert not delivered, will retry: {e}", file=sys.stderr)
            continue
        if key is None:
            state["open"].pop(fid, None)
        else:
            state["open"][fid] = key
        state["alerts"] = (state["alerts"] + [{"time": f"{now:%H:%M}", "text": text}])[-50:]
        with open(folder / "alerts.log", "a", encoding="utf-8") as f:
            f.write(f"{now:%Y-%m-%d %H:%M} {text}\n")
    write(state_file, json.dumps(state, indent=1))
    write(folder / "report.json", json.dumps(rep, indent=2))
    live = {"generated": time.time(), "stale_after": max(every * 3, 60), "note": live_note, "alerts": state["alerts"]}
    write(folder / "status.html", render(rep, sample=cfg["data_source"] == "fake", refresh=min(max(every, 2), 30), live=live))
    n = sum(f["status"] in PROBLEMS for f in rep["files"])
    print(f"{now:%H:%M} checked {len(rep['files'])} files, {n} with problems" + (f"  (AI not available: {rep['ai_error']})" if rep["ai_error"] else ""))
    return rep


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--demo", action="store_true")
    a.add_argument("--once", action="store_true")
    a.add_argument("--no-ai", action="store_true")
    a.add_argument("--config", default="config.json")
    a.add_argument("--speed", type=float, default=2, help="demo: real seconds per 5 simulated minutes")
    a = a.parse_args()
    os.chdir(Path(__file__).resolve().parent)  # Task Scheduler starts in another folder
    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    tz = timezone(timedelta(hours=cfg["utc_offset_hours"]))
    lock = socket.socket()  # only one monitor at a time, or alerts would be sent twice
    try:
        lock.bind(("127.0.0.1", 47653))
    except OSError:
        sys.exit("Another monitor is already running.")
    if a.demo:
        cfg["data_source"], cfg["live"]["webhook_url"] = "fake", ""  # never send demo alerts to real people
        folder = Path("output/demo")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "state.json").unlink(missing_ok=True)
        now = datetime.now(tz).replace(hour=5, minute=0, second=0, microsecond=0)
        print("Open output/demo/status.html in a browser. Playing 05:00 to 15:00.")
        while now.hour < 15:
            check(cfg, now.date(), now, not a.no_ai, folder, " (demo clock)", a.speed)
            now += timedelta(minutes=5)
            time.sleep(a.speed)
        return
    every = cfg["live"]["check_every_sec"]
    print(f"Live monitoring, every {every} seconds. Open output/status.html in a browser. Ctrl+C stops it.")
    while True:
        began = time.monotonic()
        now = datetime.now(tz)
        try:
            check(cfg, now.date(), now, not a.no_ai, Path("output"), "", every)
        except Exception as e:  # keep monitoring; the page warns if checks keep failing
            print(f"{now:%H:%M} CHECK FAILED: {type(e).__name__}: {e}", file=sys.stderr)
            if a.once:
                sys.exit(1)
        if a.once:
            return
        time.sleep(max(1, every - (time.monotonic() - began)))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Stopped.")
