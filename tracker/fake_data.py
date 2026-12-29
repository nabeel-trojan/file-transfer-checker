"""Creates fake S3 listings and Elastic-style logs. Also writes the true answers,
which only the tests read, so we can prove the checker is right."""
import json, random
from datetime import datetime, timedelta, timezone
from pathlib import Path

# scenario -> the answer the checker must give: (status, stage, cause)
TRUTH = {
    "ok": ("on_time", None, None),
    "retry_ok": ("on_time", None, None),
    "late": ("late", "fetch", "arrived_late"),
    "slow_process": ("late", "process", "process_slow"),
    "not_found": ("missing", "fetch", "source_not_ready"),
    "wrong_date": ("missing", "fetch", "wrong_date"),
    "no_log": ("missing", "fetch", "job_not_run"),
    "auth": ("failed", "fetch", "login"),
    "network": ("failed", "fetch", "connection"),
    "empty": ("failed", "fetch", "too_small"),
    "process_error": ("failed", "process", "process_error"),
    "process_stuck": ("failed", "process", "process_stuck"),
    "process_never": ("failed", "process", "process_not_started"),
    "output_missing": ("failed", "process", "output_missing"),
    "push_error": ("failed", "push", "connection"),
    "push_partial": ("failed", "push", "size_mismatch"),
    "push_retry": ("on_time", None, None),
    "push_recovers_late": ("late", "push", "push_slow"),
    "push_never": ("failed", "push", "push_not_started"),
}
DEMO = {"payroll": "wrong_date", "payroll_adj": "push_retry", "bank_stmt": "retry_ok", "fx_rates": "late",
        "store_sales": "output_missing", "web_orders": "process_stuck", "stock": "ok",
        "shipments": "push_error", "supplier_price": "auth", "supplier_inv": "ok"}


def make_day(cfg, day, scenarios, seed=7):
    """Return (s3_objects, logs) for a whole day."""
    rnd = random.Random(seed)
    tz = timezone(timedelta(hours=cfg["utc_offset_hours"]))
    midnight = datetime(day.year, day.month, day.day, tzinfo=tz)
    d = f"{day:%Y%m%d}"
    s3, logs = [], []
    utc = lambda t: t.astimezone(timezone.utc).isoformat()

    def log(t, stage, event, file, msg, **extra):
        logs.append({"@timestamp": utc(t), "stage": stage, "event": event, "file": file, "message": msg, **extra})

    def put(key, size, t):
        s3.append({"key": key, "size": size, "last_modified": utc(t)})

    for f in cfg["files"]:
        if day.weekday() not in f["days"]:
            continue
        sc = scenarios[f["id"]]
        h, m = map(int, f["due"].split(":"))
        due = midnight + timedelta(hours=h, minutes=m)
        mins = lambda n: timedelta(minutes=n)
        name = f["input"].replace("{date}", d)
        size = int(f["min_kb"] * 1024 * rnd.uniform(2, 4))
        t = due - mins(rnd.randint(2, 20))
        if sc == "late":
            t = due + mins(f["grace_min"] + rnd.randint(5, 60))
        if sc == "no_log":
            continue
        if sc in ("not_found", "wrong_date", "auth", "network"):
            msg = {"auth": "SFTP login failed: Permission denied (publickey)",
                   "network": "SFTP connect timed out after 30s"}.get(sc, "No such file on source: " + name)
            for i in range(3):
                log(t + mins(10 * i), "fetch", "error", name, msg)
            if sc == "wrong_date":
                old = f["input"].replace("{date}", f"{day - timedelta(days=1):%Y%m%d}")
                put("inbound/" + old, size, t)
                log(t, "fetch", "success", old, "Downloaded to S3", bytes=size)
            continue
        if sc == "retry_ok":
            log(t - mins(5), "fetch", "error", name, "Connection reset by peer")
        if sc == "empty":
            size = 0
        put("inbound/" + name, size, t)
        log(t, "fetch", "success", name, "Downloaded to S3", bytes=size)
        if sc in ("empty", "process_never"):
            continue
        t += mins(1)
        log(t, "process", "start", name, "Processing started")
        if sc == "process_stuck":
            continue
        t += mins(f["process_max_min"] + 12 if sc == "slow_process" else rnd.randint(1, f["process_max_min"] - 3))
        if sc == "process_error":
            log(t, "process", "error", name, "Row 4182: expected 12 columns, found 11")
            continue
        outs = [o.replace("{date}", d) for o in f["outputs"]]
        made = outs[:-1] if sc == "output_missing" else outs
        log(t, "process", "success", name, f"Created {len(made)} file(s)", outputs=made)
        for o in made:
            osize = int(size * rnd.uniform(.5, .9) / len(outs))
            put("outbound/" + o, osize, t)
            if sc == "push_never":
                continue
            if sc in ("push_retry", "push_recovers_late"):
                log(t + mins(1), "push", "error", o, "Connection reset by peer")
                log(t + mins(f["push_max_min"] + (20 if sc == "push_recovers_late" else -1)), "push", "success", o, "Uploaded to destination", bytes=osize)
                continue
            p = t + mins(rnd.randint(1, f["push_max_min"] - 2))
            if sc == "push_error":
                log(p, "push", "error", o, "SFTP connection refused by destination")
            else:
                log(p, "push", "success", o, "Uploaded to destination",
                    bytes=osize // 2 if sc == "push_partial" else osize)
    # The log shipper writes a heartbeat, which shows that log delivery itself is alive.
    for i in range(0, 24 * 60, 5):
        logs.append({"@timestamp": utc(midnight + timedelta(minutes=i)), "stage": "monitor", "event": "heartbeat"})
    return s3, logs


def make_history(cfg, end, days=60, seed=3):
    """Arrival history for learn_patterns.py: only healthy S3 arrivals, with a few late ones."""
    rnd = random.Random(seed)
    tz = timezone(timedelta(hours=cfg["utc_offset_hours"]))
    out = []
    for n in range(1, days + 1):
        day = end - timedelta(days=n)
        for f in cfg["files"]:
            if day.weekday() not in f["days"]:
                continue
            h, m = map(int, f["due"].split(":"))
            t = datetime(day.year, day.month, day.day, h, m, tzinfo=tz) + timedelta(
                minutes=rnd.randint(70, 150) if rnd.random() < .02 else -rnd.randint(2, 20))
            out.append({"key": "inbound/" + f["input"].replace("{date}", f"{day:%Y%m%d}"),
                        "size": int(f["min_kb"] * 1024 * rnd.uniform(2, 4)),
                        "last_modified": t.astimezone(timezone.utc).isoformat()})
    return out


def save(cfg, day, folder="data"):
    s3, logs = make_day(cfg, day, DEMO)
    p = Path(folder)
    p.mkdir(exist_ok=True)
    for name, data in (("s3_objects", s3), ("elastic_logs", logs), ("s3_history", make_history(cfg, day))):
        (p / f"{name}.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
