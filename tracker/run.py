"""One check of the fake demo day. For live monitoring use live.py.
  python run.py                 demo day, checked at 12:00
  python run.py --now 10:00     same day at another time
  python run.py --no-ai         skip Ollama
"""
import argparse, json, sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import fake_data
from checker import PROBLEMS, check_day
from explain import explain
from page import LABEL, render


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--day", type=date.fromisoformat)
    a.add_argument("--now", default="12:00", help="check time, HH:MM")
    a.add_argument("--no-ai", action="store_true")
    a = a.parse_args()
    cfg = json.loads(Path("config.json").read_text(encoding="utf-8"))
    tz = timezone(timedelta(hours=cfg["utc_offset_hours"]))
    day = a.day or datetime.now(tz).date()
    now = datetime.combine(day, datetime.strptime(a.now, "%H:%M").time(), tz)
    fake_data.save(cfg, day)
    s3 = json.loads(Path("data/s3_objects.json").read_text(encoding="utf-8"))
    logs = json.loads(Path("data/elastic_logs.json").read_text(encoding="utf-8"))
    rep = check_day(cfg, day, now, s3, logs)
    if not a.no_ai:
        print(f"Asking {cfg['ollama']['model']} for explanations...")
    explain(cfg, rep, PROBLEMS, not a.no_ai)
    Path("output").mkdir(exist_ok=True)
    Path("output/report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
    Path("output/status.html").write_text(render(rep, sample=True), encoding="utf-8")
    for f in rep["files"]:
        print(f"{LABEL[f['status']]:8} {f['file']:24} {f['stage'] if f['cause'] else ''}")
    if rep["ai_error"]:
        print(f"AI not available ({rep['ai_error']}). Standard explanations were used.", file=sys.stderr)
    print("\n" + rep["summary"] + "\nOpen output/status.html in a browser.")


if __name__ == "__main__":
    main()
