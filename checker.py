"""The rules. Plain code decides every status; the AI only explains the result.

waiting  not here, and due time + grace has not passed
missing  not here, and due time + grace has passed
failed   the transfer reported an error, or the file arrived with 0 bytes
late     arrived complete, but after due time + grace
unusual  arrived complete and in time, but its time or size is not normal for this file
ok       arrived complete and in time
If a file was tried more than once, the latest try counts.
"""
from collections import defaultdict
from datetime import datetime, timedelta
from statistics import median

GROUP_SIZE = 3  # this many files with the same problem from one source become one group
MIN_HISTORY = 10  # past days needed before the pattern check starts
MIN_MINUTES = 10  # smaller differences from the usual time are never unusual
MIN_SIZE_SHARE = 0.2  # nor are size differences below 20% of the usual size


def outside_normal(value, past, smallest):
    """True if value is more than 3 usual spreads from the median of the past values."""
    middle = median(past)
    spread = 1.4826 * median(abs(v - middle) for v in past)
    return abs(value - middle) > max(3 * spread, smallest)


def pattern_problem(minutes, size, past, result, due):
    """Compares a good file with its past days. Returns a reason code or None."""
    if len(past) < MIN_HISTORY:
        return None
    times, sizes = [p["minutes_from_due"] for p in past], [p["size_bytes"] for p in past]
    result["usual_arrival"] = (due + timedelta(minutes=median(times))).strftime("%H:%M")
    result["usual_size_bytes"] = int(median(sizes))
    if outside_normal(size, sizes, MIN_SIZE_SHARE * median(sizes)):
        return "UNUSUAL_SIZE"
    if outside_normal(minutes, times, MIN_MINUTES):
        return "UNUSUAL_TIME"
    return None


def check_file(item, day, now, tries, past):
    due = datetime.fromisoformat(f"{day}T{item['due']}:00")
    deadline = due + timedelta(minutes=item["grace_minutes"])
    result = {
        "file": item["name"].format(date=day), "due": item["due"],
        "grace_minutes": item["grace_minutes"], "next_job": item["next_job"],
        "arrived": None, "size_bytes": None, "minutes_late": 0,
        "usual_arrival": None, "usual_size_bytes": None,
        "status": None, "reason": None, "error_message": None,
    }
    if not tries:
        result["status"] = "missing" if now > deadline else "waiting"
        result["reason"] = "NOT_ARRIVED" if now > deadline else None
        return result

    last = max(tries, key=lambda r: r["time"])
    when = datetime.fromisoformat(last["time"])
    result["arrived"] = when.strftime("%H:%M")
    result["size_bytes"] = last["size_bytes"]
    if when > deadline:
        result["minutes_late"] = int((when - due).total_seconds() // 60)
    if last["result"] != "ok":
        result.update(status="failed", reason=last["error_code"] or "UNKNOWN_ERROR",
                      error_message=last["error_message"])
    elif last["size_bytes"] == 0:
        result.update(status="failed", reason="EMPTY_FILE")
    elif when > deadline:
        result.update(status="late", reason="ARRIVED_LATE")
    else:
        minutes = (when - due).total_seconds() / 60
        result["reason"] = pattern_problem(minutes, last["size_bytes"], past, result, due)
        result["status"] = "unusual" if result["reason"] else "ok"
    return result


def check(expected, data):
    now = datetime.fromisoformat(data["check_time"])
    tries = defaultdict(list)
    for record in data["records"]:
        if datetime.fromisoformat(record["time"]) <= now:
            tries[(record["source"], record["file"])].append(record)

    sources, problems = [], []
    for source in expected["sources"]:
        files = [check_file(item, data["day"], now,
                            tries.pop((source["id"], item["name"].format(date=data["day"])), []),
                            data["history"].get(item["name"], []))
                 for item in source["files"]]
        bad = defaultdict(list)
        for f in files:
            if f["status"] in ("late", "missing", "failed", "unusual"):
                bad[(f["status"], f["reason"])].append(f)
        for (status, reason), group in bad.items():
            batches = [group] if len(group) >= GROUP_SIZE else [[f] for f in group]
            for batch in batches:
                problems.append({
                    "id": f"{source['id']}:{reason}" if len(batch) > 1 else batch[0]["file"],
                    "source": source["name"], "status": status, "reason": reason,
                    "grouped": len(batch) > 1, "files_expected_from_source": len(files),
                    "files": batch,
                })
        sources.append({"id": source["id"], "name": source["name"], "files": files,
                        "problem_count": sum(len(g) for g in bad.values())})

    order = {"failed": 0, "missing": 1, "late": 2, "unusual": 3}
    problems.sort(key=lambda p: (-len(p["files"]), order[p["status"]]))
    counts = {s: 0 for s in ("ok", "late", "missing", "failed", "unusual", "waiting")}
    for source in sources:
        for f in source["files"]:
            counts[f["status"]] += 1
    return {"day": data["day"], "check_time": now.strftime("%H:%M"), "scenario": data["scenario"],
            "pushing": data["pushing"],
            "counts": counts, "sources": sources, "problems": problems,
            "unexpected": [{"source": s, "file": f} for s, f in tries]}
