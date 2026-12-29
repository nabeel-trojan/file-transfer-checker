"""The rules. No AI here: the same evidence always gives the same status.

Each file goes through fetch -> process -> push. We report the FIRST stage that broke.
Statuses: on_time, late, missing, failed, waiting (still has time), unknown (evidence unavailable).
"""
import re
from datetime import datetime, timedelta, timezone

PROBLEMS = ("missing", "failed", "late", "unknown")


def parse(t):
    return datetime.fromisoformat(t.replace("Z", "+00:00"))


def error_cause(msg, default):
    m = msg.lower()
    if re.search(r"permission denied|login|auth|password|publickey", m):
        return "login"
    if re.search(r"no such file|not found", m):
        return "source_not_ready"
    if re.search(r"timed? ?out|refused|reset|unreachable|connect", m):
        return "connection"
    return default


def check_day(cfg, day, now, s3, logs):
    """s3 and logs may be None if that system could not be read."""
    tz = timezone(timedelta(hours=cfg["utc_offset_hours"]))
    # Ignore anything after `now`, so a past moment can be replayed.
    objs = {o["key"]: o for o in s3 or [] if parse(o["last_modified"]) <= now}
    logs_now = sorted((l for l in logs or [] if parse(l["@timestamp"]) <= now), key=lambda l: parse(l["@timestamp"]))
    newest = parse(logs_now[-1]["@timestamp"]) if logs_now else None
    logs_ok = newest is not None and now - newest <= timedelta(minutes=cfg["log_max_age_min"])
    by = {}
    for l in logs_now:
        if l.get("file"):
            by.setdefault((l["stage"], l["file"]), []).append(l)
    results, used = [], set()
    for f in cfg["files"]:
        if day.weekday() in f["days"]:
            r = check_file(f, day, now, tz, objs, by, s3 is not None, logs_ok)
            used.add("inbound/" + r["file"])
            results.append(r)
    extra = [k for k, o in objs.items() if k.startswith("inbound/") and k not in used
             and parse(o["last_modified"]).astimezone(tz).date() == day]
    return {"day": str(day), "now": now.astimezone(tz).isoformat(), "s3_ok": s3 is not None,
            "logs_ok": logs_ok, "files": results, "unexpected": sorted(extra)}


def check_file(f, day, now, tz, objs, by, s3_ok, logs_ok):
    d = f"{day:%Y%m%d}"
    name = f["input"].replace("{date}", d)
    h, m = map(int, f["due"].split(":"))
    due = datetime(day.year, day.month, day.day, h, m, tzinfo=tz)
    deadline = due + timedelta(minutes=f["grace_min"])
    local = lambda t: f"{t.astimezone(tz):%H:%M}"
    r = {"id": f["id"], "file": name, "source": f["source"], "owner": f["owner"], "destination": f["destination"],
         "due": f["due"], "status": "waiting", "stage": None, "cause": None, "evidence": [],
         "stages": {s: {"state": "pending", "time": None} for s in ("fetch", "process", "push")}}
    late = None  # (stage, cause) of the first slow stage

    def done(stage, t):
        r["stages"][stage] = {"state": "ok", "time": local(t)}

    def end(status, stage, cause, *evidence):
        # Without fresh logs we cannot tell a real fault from delayed evidence.
        if not logs_ok and status in ("missing", "failed"):
            status, cause = "unknown", "logs_stale"
        r.update(status=status, stage=stage, cause=cause)
        r["evidence"] += [e for e in evidence if e]
        r["stages"][stage]["state"] = {"waiting": "pending"}.get(status, status)
        return r

    def running(stage):
        """Stage still has time. If an earlier stage was already late, keep saying so."""
        r["stages"][stage]["state"] = "pending"
        if late:
            r["stages"][late[0]]["state"] = "late"
            r.update(status="late", stage=late[0], cause=late[1])
        return r

    if not s3_ok:
        return end("unknown", "fetch", "s3_unreadable", "S3 listing could not be read")

    # 1. FETCH
    obj = objs.get("inbound/" + name)
    fl = by.get(("fetch", name), [])
    if not obj:
        if now <= deadline:
            return running("fetch")
        errs = [l for l in fl if l["event"] == "error"]
        pat = re.compile("inbound/" + re.escape(f["input"]).replace(re.escape("{date}"), r"\d{8}") + "$")
        wrong = [k for k, o in objs.items() if pat.match(k) and parse(o["last_modified"]).astimezone(tz).date() == day]
        ev = [f"Not in S3 at {local(now)}; it was due at {f['due']}"]
        if wrong:
            return end("missing", "fetch", "wrong_date", *ev, f"Today's delivery has another date: {wrong[0].split('/')[-1]}")
        if not errs:
            return end("missing", "fetch", "job_not_run", *ev, "No fetch log for this file today")
        cause = error_cause(errs[-1]["message"], "fetch_error")
        return end("missing" if cause == "source_not_ready" else "failed", "fetch", cause, *ev,
                   f"{len(errs)} fetch error(s), last at {local(parse(errs[-1]['@timestamp']))}: {errs[-1]['message']}")
    t = parse(obj["last_modified"])
    done("fetch", t)
    if obj["size"] < f["min_kb"] * 1024:
        return end("failed", "fetch", "too_small", f"Size is {obj['size'] / 1024:.0f} KB; normal minimum is {f['min_kb']} KB")
    if t > deadline:
        late = ("fetch", "arrived_late")
        r["evidence"].append(f"Arrived at {local(t)}; it was due at {f['due']} ({f['grace_min']} min allowed)")

    # 2. PROCESS (any success wins, so a retry that worked is not reported)
    pl = by.get(("process", name), [])
    ok = next((l for l in pl if l["event"] == "success"), None)
    limit = t + timedelta(minutes=f["process_max_min"])
    if not ok:
        if pl and pl[-1]["event"] == "error":
            return end("failed", "process", "process_error", f"Processor error at {local(parse(pl[-1]['@timestamp']))}: {pl[-1]['message']}")
        if now <= limit:
            return running("process")
        if pl:
            return end("failed", "process", "process_stuck", f"Started at {local(parse(pl[-1]['@timestamp']))} and has not finished; normal limit is {f['process_max_min']} min")
        return end("failed", "process", "process_not_started", f"In S3 since {local(t)}, but there is no processor log")
    t = parse(ok["@timestamp"])
    done("process", t)
    if t > limit and not late:
        late = ("process", "process_slow")
        r["evidence"].append(f"Processing finished at {local(t)}; normal limit was {local(limit)}")
    outs = [o.replace("{date}", d) for o in f["outputs"]]
    gone = [o for o in outs if "outbound/" + o not in objs]
    if gone and now - t < timedelta(minutes=1):  # S3 and log clocks can differ slightly
        return running("process")
    if gone:
        return end("failed", "process", "output_missing", f"{len(outs) - len(gone)} of {len(outs)} output files are in S3. Not found: {', '.join(gone)}")

    # 3. PUSH (every output must arrive in full)
    limit, last, pending = t + timedelta(minutes=f["push_max_min"]), t, False
    for o in outs:
        size, ul = objs["outbound/" + o]["size"], by.get(("push", o), [])
        wins = [l for l in ul if l["event"] == "success"]
        good = next((l for l in wins if l.get("bytes") == size), None)
        if good:
            last = max(last, parse(good["@timestamp"]))
        elif wins:
            return end("failed", "push", "size_mismatch", f"{o}: sent {wins[-1].get('bytes')} of {size} bytes")
        elif ul and ul[-1]["event"] == "error":
            return end("failed", "push", error_cause(ul[-1]["message"], "push_error"), f"{o}: {ul[-1]['message']} at {local(parse(ul[-1]['@timestamp']))}")
        elif now > limit:
            return end("failed", "push", "push_not_started", f"{o} is ready in S3 since {local(t)}, but there is no push log")
        else:
            pending = True
    if pending:
        return running("push")
    done("push", last)
    if last > limit and not late:
        late = ("push", "push_slow")
        r["evidence"].append(f"Push finished at {local(last)}; normal limit was {local(limit)}")
    if late:
        r["stages"][late[0]]["state"] = "late"
        r.update(status="late", stage=late[0], cause=late[1])
        r["evidence"].append("The file has now reached the destination")
    else:
        r["status"] = "on_time"
    return r
