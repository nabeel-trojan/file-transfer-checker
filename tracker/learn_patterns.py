"""Learns file patterns from past S3 arrivals and SUGGESTS rules. A person must approve them.
Usage: python learn_patterns.py     (reads data/s3_history.json, writes output/suggested_rules.json)"""
import json, re, statistics
from datetime import timedelta, timezone
from pathlib import Path
from checker import parse

NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def to_pattern(name):
    name = re.sub(r"(?<!\d)20\d{2}(0[1-9]|1[0-2])([0-2]\d|3[01])(?!\d)", "{date}", name)
    name = re.sub(r"(?<!\d)20\d{2}-(0[1-9]|1[0-2])-([0-2]\d|3[01])(?!\d)", "{date-}", name)
    return re.sub(r"(?<![A-Za-z\d])\d+(?!\d)", "{seq}", name)


def learn(history, offset, min_days=15):
    tz = timezone(timedelta(hours=offset))
    groups, dates = {}, set()
    for o in history:
        t = parse(o["last_modified"]).astimezone(tz)
        dates.add(t.date())
        groups.setdefault(to_pattern(o["key"].split("/")[-1]), []).append((t, o["size"]))
    out = []
    for pat, rows in sorted(groups.items()):
        seen = {t.date() for t, _ in rows}
        # A weekday counts if the file came on at least 60% of those weekdays.
        days = [w for w in range(7) if (n := sum(d.weekday() == w for d in dates)) and sum(d.weekday() == w for d in seen) / n >= .6]
        mins = sorted(t.hour * 60 + t.minute for t, _ in rows)
        due = min(-(-mins[int(.95 * (len(mins) - 1))] // 5) * 5, 1435)   # 95% had arrived, rounded up to 5 min
        size = statistics.quantiles([s for _, s in rows], n=20)[0] if len(rows) > 1 else rows[0][1]
        enough = len(seen) >= min_days and bool(days)
        out.append({"input": pat, "days": days, "day_names": [NAMES[d] for d in days], "due": f"{due // 60:02d}:{due % 60:02d}",
                    "files_per_day": round(len(rows) / len(seen), 1), "min_kb": max(1, int(size / 1024 / 2)),
                    "days_seen": len(seen), "confidence": "good" if enough else "too little history - set by hand", "approved": False})
    return out


if __name__ == "__main__":
    cfg = json.loads(Path("config.json").read_text(encoding="utf-8"))
    rules = learn(json.loads(Path("data/s3_history.json").read_text(encoding="utf-8")), cfg["utc_offset_hours"])
    Path("output").mkdir(exist_ok=True)
    Path("output/suggested_rules.json").write_text(json.dumps(rules, indent=2), encoding="utf-8")
    for r in rules:
        print(f"{r['input']:24} due {r['due']}  min {r['min_kb']:>5} KB  {len(r['days'])} days/week  {r['confidence']}")
    print("Saved output/suggested_rules.json. Review it, then copy approved rules into config.json.")
