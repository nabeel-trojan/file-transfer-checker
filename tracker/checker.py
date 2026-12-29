"""The rules. No AI here: the same events always give the same status.

Each file goes through pull -> process -> deliver and is followed by its UUID. We report the FIRST stage that broke.
The limits are learned from past events (learn_patterns.py), not typed in.
Statuses: on_time, late, missing, failed, waiting (still has time), unknown (no events to judge by).
"""
import re
from collections import defaultdict
from datetime import datetime, timedelta
from learn_patterns import file_type, first_ok, journeys, name_date

PROBLEMS = ("missing", "failed", "late", "unknown")
STAGES = ("pull", "process", "deliver")
GROUP_SIZE = 3  # this many files with the same problem become one problem with a common cause
# When a whole service stops, some files are "not started" and one may be "not finished". Both mean the same.
SERVICE_CAUSES = {"process_stuck": "processor_down", "process_not_started": "processor_down", "deliver_not_started": "delivery_down", "deliver_stuck": "delivery_down"}


def error_cause(msg, default):
    m = msg.lower()
    if re.search(r"permission denied|login|auth|password|publickey", m):
        return "login"
    if re.search(r"no such file|not found", m):
        return "source_not_ready"
    if re.search(r"timed? ?out|refused|reset|unreachable|connect", m):
        return "connection"
    return default


def check_day(cfg, rules, day, now, events):
    """events is None if Elastic could not be read."""
    seen = [e for e in events or [] if e["t"] <= now]  # ignore anything after `now`, so a past moment can be replayed
    by_type, unexpected = defaultdict(list), []
    known = {(r["source"], r["type"]) for r in rules}
    for uid, es in journeys(seen).items():
        pull = next((e for e in es if e["stage"] == "pull"), None)
        if pull and (pull["source"], file_type(pull["file"])) in known:
            by_type[(pull["source"], file_type(pull["file"]))].append((uid, es))
        elif pull:
            unexpected.append(pull["file"])
    files = []
    for r in rules:
        found = by_type[(r["source"], r["type"])]
        files += [check_file(cfg, r, day, now, uid, es) for uid, es in found]
        if r["ready"] and day.weekday() in r["days"]:
            files += [absent(cfg, r, day, now, events is not None) for _ in range(r["files_per_day"] - len(found))]
    no_events(files, seen, now)
    for f in files:
        same = [x for x in files if x["source"] == f["source"] and x is not f]
        if f["cause"] == "never_arrived" and same:
            ok = [x["file"] for x in same if x["stages"]["pull"]["state"] in ("ok", "late")]
            f["evidence"].append(f"Other files from {f['source']} did arrive today: {', '.join(ok[:3])}" if ok
                                 else f"No other file from {f['source']} has arrived today either")
    return {"day": str(day), "now": now.isoformat(), "elastic_ok": events is not None, "files": files,
            "problems": group(files), "unexpected": sorted(unexpected)}


def blank(cfg, r, day):
    on = day - timedelta(days=r["date_shift"])
    name = r["type"].replace("{date}", f"{on:%Y%m%d}").replace("{date-}", str(on)).replace("{seq}", "#")
    return {"file": name, "uuid": None, "source": r["source"], "owner": cfg["owners"].get(r["source"], r["source"] + " team"),
            "destination": r["destination"], "type": r["type"], "usual": r["usual_arrival"], "expected_by": r["expected_by"],
            "learning": not r["ready"], "status": "waiting", "stage": None, "cause": None, "evidence": [],
            "stages": {s: {"state": "pending", "time": None} for s in STAGES}}


def end(f, status, stage, cause, *evidence):
    f.update(status=status, stage=stage, cause=cause)
    f["evidence"] += evidence
    f["stages"][stage]["state"] = status
    return f


def deadline_of(r, day, now):
    h, m = map(int, r["alert_after"].split(":"))
    return datetime(day.year, day.month, day.day, h, m, tzinfo=now.tzinfo)


def absent(cfg, r, day, now, elastic_ok):
    f = blank(cfg, r, day)
    if not elastic_ok:
        return end(f, "unknown", "pull", "elastic_unreadable", "Elastic could not be read")
    if now <= deadline_of(r, day, now):
        return f
    f["overdue_since"] = deadline_of(r, day, now)
    return end(f, "missing", "pull", "never_arrived",
               f"No event for this file today. It usually comes at {r['usual_arrival']} and is almost always here by {r['expected_by']}")


def no_events(files, seen, now):
    """If nothing at all has come in since several sources became overdue, the events are the problem, not the files."""
    last = max((e["t"] for e in seen), default=None)
    quiet = [f for f in files if f.get("overdue_since") and (last is None or f["overdue_since"] > last)]
    if len(quiet) >= GROUP_SIZE and len({f["source"] for f in quiet}) > 1:
        for f in quiet:
            f["evidence"] = []
            end(f, "unknown", "pull", "no_events", "No events from any source have reached Elastic since "
                + (f"{last.astimezone(now.tzinfo):%H:%M}" if last else "the start of the day"))
    for f in files:
        f.pop("overdue_since", None)


def check_file(cfg, r, day, now, uid, es):
    f = blank(cfg, r, day)
    local = lambda t: f"{t.astimezone(now.tzinfo):%H:%M}"
    pulls = [e for e in es if e["stage"] == "pull"]
    f.update(uuid=uid, file=pulls[0]["file"])
    deadline = deadline_of(r, day, now)
    late = None  # (stage, cause) of the first slow stage

    def running():
        """The next stage still has time. If an earlier stage was late, keep saying so."""
        if late:
            f.update(status="late", stage=late[0], cause=late[1])
        return f

    def done(stage, t):
        f["stages"][stage] = {"state": "ok", "time": local(t)}

    # 1. PULL (any success wins, so a retry that worked is not a problem)
    ok = first_ok(es, "pull")
    if not ok:
        if now <= deadline and not f["learning"]:
            return f  # a retry may still work
        cause = error_cause(pulls[-1]["message"], "pull_error")
        return end(f, "missing" if cause == "source_not_ready" else "failed", "pull", cause,
                   f"{len(pulls)} failed tries, last at {local(pulls[-1]['t'])}: {pulls[-1]['message']}")
    t = ok["t"]
    done("pull", t)
    named = name_date(ok["file"])
    if named and (day - named).days != r["date_shift"] and not f["learning"]:
        return end(f, "missing", "pull", "wrong_date", f"The file that came at {local(t)} has the date {named} in its name")
    if ok["bytes"] == 0:
        return end(f, "failed", "pull", "empty", f"Arrived at {local(t)} with 0 bytes. Its usual size is {r['usual_kb']} KB")
    if ok["bytes"] is not None and ok["bytes"] < r["min_kb"] * 1024 and not f["learning"]:
        return end(f, "failed", "pull", "too_small", f"Size is {ok['bytes'] / 1024:.0f} KB. Its usual size is {r['usual_kb']} KB")
    if t > deadline and not f["learning"]:
        late = ("pull", "arrived_late")
        f["stages"]["pull"]["state"] = "late"
        f["evidence"].append(f"Arrived at {local(t)}. It usually comes at {r['usual_arrival']} and is almost always here by {r['expected_by']}")

    # 2 and 3. PROCESS, then DELIVER
    size = None
    for stage, word in (("process", "Processing"), ("deliver", "Delivery")):
        mine, ok = [e for e in es if e["stage"] == stage], first_ok(es, stage)
        limit = t + timedelta(minutes=r[stage + "_max_min"])
        if not ok:
            if mine and mine[-1]["event"] == "error":
                if now <= limit and stage == "deliver":
                    return running()  # the delivery service tries again
                return end(f, "failed", stage, error_cause(mine[-1]["message"], "deliver_error") if stage == "deliver" else "process_error",
                           f"{word} error at {local(mine[-1]['t'])}: {mine[-1]['message']}")
            if now <= limit:
                return running()
            usual = f"This step usually takes {r[stage + '_usual_min']} min"
            if mine:
                return end(f, "failed", stage, stage + "_stuck", f"{word} started at {local(mine[0]['t'])} and has not finished. {usual}")
            return end(f, "failed", stage, stage + "_not_started", f"Ready since {local(t)}, but {word.lower()} has not started. {usual}")
        if stage == "deliver" and None not in (ok["bytes"], size) and ok["bytes"] != size:
            return end(f, "failed", stage, "size_mismatch", f"Sent {ok['bytes']} of {size} bytes")
        took = (ok["t"] - t).total_seconds() / 60
        t, size = ok["t"], ok["bytes"]
        done(stage, t)
        if stage == "process":
            f["delivered_as"] = ok["file"]
        if t > limit and not late:
            late = (stage, stage + "_slow")
            f["stages"][stage]["state"] = "late"
            f["evidence"].append(f"{word} took {took:.0f} min. It usually takes {r[stage + '_usual_min']} min")
    if late:
        f.update(status="late", stage=late[0], cause=late[1])
        f["evidence"].append("The file has now reached the destination")
    else:
        f["status"] = "on_time"
    return f


def group(files):
    """Turns files into problems. Many files with the same fault are shown once, with one common cause."""
    bad, problems = [f for f in files if f["status"] in PROBLEMS], []

    def take(members, cause, scope):
        for f in members:
            bad.remove(f)
        first = members[0]
        many = len(members) > 1
        sources = list(dict.fromkeys(f["source"] for f in members))
        same = lambda key, other: first[key] if len({f[key] for f in members}) == 1 else other
        ev = list(first["evidence"])
        if many:
            if scope == "source":
                total = sum(f["source"] == first["source"] for f in files)
                fine = [s for s in dict.fromkeys(f["source"] for f in files) if s != first["source"]
                        and any(f["source"] == s and f["stages"][first["stage"]]["state"] == "ok" for f in files)]
                ev = [f"{len(members)} of {total} files from {first['source']} have the same problem"]
                if fine:
                    ev.append(f"The same step worked today for {', '.join(fine)}")
            else:
                ev = [f"{len(members)} files from {len(sources)} different sources stopped at the same step"]
            ev.append(f"Example, {first['file']}: {first['evidence'][0]}")
        problems.append({"id": f"{scope}:{sources[0]}:{cause}" if many else first["type"], "scope": scope if many else "file",
                         "status": first["status"], "stage": first["stage"], "cause": cause, "source": sources[0] if len(sources) == 1 else "Several sources",
                         "sources": sources, "owner": same("owner", "the source teams"), "destination": same("destination", "several destinations"),
                         "files": [f["file"] for f in members], "evidence": ev})

    across = defaultdict(list)
    for f in bad:
        across[SERVICE_CAUSES.get(f["cause"]) or (f["cause"] if f["status"] == "unknown" else None)].append(f)
    for cause, fs in across.items():
        if cause and len(fs) >= GROUP_SIZE and len({f["source"] for f in fs}) > 1:
            take(fs, cause, "service")
    one = defaultdict(list)
    for f in bad:
        one[(f["source"], f["stage"], f["cause"])].append(f)
    for (_, _, cause), fs in one.items():
        for members in [fs] if len(fs) >= GROUP_SIZE else [[f] for f in fs]:
            take(members, cause, "source")
    problems.sort(key=lambda p: (-len(p["files"]), PROBLEMS.index(p["status"])))
    return problems
