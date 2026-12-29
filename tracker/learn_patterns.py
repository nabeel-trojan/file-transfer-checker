"""Learns what is normal for each file type from past events in Elastic. Plain statistics, no AI.

For each type: the days it comes, files per day, arrival time, size, and time per stage.
Times and sizes come only from files that reached their destination, without outliers, so a bad day does not become normal.
A person can correct any learned value under "overrides" in config.json."""
import math, re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from statistics import median

NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MIN_DAYS = 12      # days needed before we raise "missing" or "late" for a type
MARGIN_MIN = 10    # extra minutes after the time by which 95% of files had arrived
DATE = re.compile(r"(?<!\d)(20\d{2})(-?)(0[1-9]|1[0-2])\2(0[1-9]|[12]\d|3[01])(?!\d)")


def parse(t):
    return datetime.fromisoformat(re.sub(r"\.\d+", "", t.replace("Z", "+00:00")))


def file_type(name):
    """PAY_20261229.csv -> PAY_{date}.csv. Long counters become {seq}; short part numbers such as _01 stay."""
    name = DATE.sub(lambda m: "{date-}" if m[2] else "{date}", name)
    return re.sub(r"(?<![A-Za-z\d])\d{4,}(?!\d)", "{seq}", name)


def name_date(name):
    m = DATE.search(name)
    try:
        return date(int(m[1]), int(m[3]), int(m[4])) if m else None
    except ValueError:
        return None


def journeys(events):
    """Groups events by UUID, so a file is followed even when its name changes on the way."""
    out = defaultdict(list)
    for e in events:
        if e["uuid"]:
            out[e["uuid"]].append(e)
    for es in out.values():
        es.sort(key=lambda e: e["t"])
    return out


def first_ok(events, stage):
    return next((e for e in events if e["stage"] == stage and e["event"] == "success"), None)


def usual(values, smallest):
    """(middle, value that covers 95%) after dropping outliers."""
    mid = median(values)
    spread = 1.4826 * median(abs(v - mid) for v in values)
    good = sorted(v for v in values if abs(v - mid) <= max(4 * spread, smallest))
    return mid, good[math.ceil(.95 * len(good)) - 1]


def hhmm(minutes):
    minutes = min(int(minutes), 1439)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def learn(events, offset, overrides=None):
    tz = timezone(timedelta(hours=offset))
    groups, came, all_days = defaultdict(list), defaultdict(set), set()
    for es in journeys(events).values():
        tried = next((e for e in es if e["stage"] == "pull"), None)
        if tried:  # a failed transfer still shows that the file was planned for that day
            came[(tried["source"], file_type(tried["file"]))].add(tried["t"].astimezone(tz).date())
            all_days.add(tried["t"].astimezone(tz).date())
        pull, proc, deliv = (first_ok(es, s) for s in ("pull", "process", "deliver"))
        if pull and proc and deliv:
            t = pull["t"].astimezone(tz)
            groups[(pull["source"], file_type(pull["file"]))].append({
                "day": t.date(), "arrival": t.hour * 60 + t.minute + t.second / 60, "size": pull["bytes"] or 0,
                "shift": (t.date() - name_date(pull["file"])).days if name_date(pull["file"]) else 0,
                "process": (proc["t"] - pull["t"]).total_seconds() / 60,
                "deliver": (deliv["t"] - proc["t"]).total_seconds() / 60, "destination": deliv["destination"]})
    rules = []
    for (source, typ), rows in groups.items():
        seen, healthy = came[(source, typ)], {r["day"] for r in rows}
        since = [d for d in all_days if d >= min(seen)]
        # A weekday counts if the file came on at least 60% of those weekdays since it first appeared.
        days = [w for w in range(7) if any(d.weekday() == w for d in since)
                and sum(d.weekday() == w for d in seen) / sum(d.weekday() == w for d in since) >= .6]
        mid, by = usual([r["arrival"] for r in rows], 15)
        sizes = sorted(r["size"] for r in rows)
        p_mid, p_by = usual([r["process"] for r in rows], 5)
        d_mid, d_by = usual([r["deliver"] for r in rows], 5)
        rule = {"type": typ, "source": source, "destination": rows[-1]["destination"], "days": days,
                "files_per_day": round(median(sum(r["day"] == d for r in rows) for d in healthy)),
                "date_shift": round(median(r["shift"] for r in rows)),
                "usual_arrival": hhmm(mid), "expected_by": hhmm(math.ceil(by)), "alert_after": hhmm(math.ceil(by) + MARGIN_MIN),
                "usual_kb": round(median(sizes) / 1024), "min_kb": max(1, round(sizes[int(.05 * len(sizes))] / 1024 / 2)),
                "process_usual_min": round(p_mid), "process_max_min": math.ceil(p_by + max(5, p_by)),
                "deliver_usual_min": round(d_mid), "deliver_max_min": math.ceil(d_by + max(5, d_by)),
                "days_seen": len(healthy), "ready": len(healthy) >= MIN_DAYS and bool(days), "corrected": False}
        if typ in (overrides or {}):
            rule.update(overrides[typ], corrected=True, ready=True)
        rules.append(rule)
    return sorted(rules, key=lambda r: (r["usual_arrival"], r["type"]))
