"""Creates fake transfer records, including 30 past days for the pattern check.
Usage: python generate_records.py [normal|easy|medium|hard|unusual]"""
import json
import random
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).parent
EXPECTED = HERE / "expected_files.json"
RECORDS = HERE / "data" / "records.json"
SCENARIOS = ("normal", "easy", "medium", "hard", "unusual")
CHECK_TIME = "10:30"  # the demo clock, so results do not depend on when you present
HISTORY_DAYS = 30


def at(day, hhmm):
    return datetime.fromisoformat(f"{day}T{hhmm}:00")


def generate(scenario, day=None):
    if scenario not in SCENARIOS:
        raise ValueError(f"Unknown scenario: {scenario}")
    day = day or date.today().isoformat()
    rng = random.Random(7)
    now = at(day, CHECK_TIME)
    records, history = [], {}
    for source in json.loads(EXPECTED.read_text(encoding="utf-8"))["sources"]:
        for item in source["files"]:
            due = at(day, item["due"])
            usual_size = rng.randint(60_000, 900_000)

            def one_day():  # normally 4 to 12 minutes early, and within 8% of the usual size
                return -rng.randint(4, 12), int(usual_size * rng.uniform(0.92, 1.08))

            history[item["name"]] = [dict(zip(("minutes_from_due", "size_bytes"), one_day()))
                                     for _ in range(HISTORY_DAYS)]
            minutes, size = one_day()
            if due > now:
                continue  # not due yet at the demo time, so nothing has arrived
            name = item["name"].format(date=day)
            record = {
                "source": source["id"], "file": name,
                "time": (due + timedelta(minutes=minutes)).isoformat(), "size_bytes": size,
                "result": "ok", "error_code": None, "error_message": None,
            }
            if scenario == "easy" and name.startswith("payroll_employees"):
                continue
            if scenario == "medium" and name.startswith("bank_statement"):
                record["time"] = (due + timedelta(minutes=47)).isoformat()
            if scenario == "medium" and name.startswith("inventory_stock"):
                record["size_bytes"] = 0
            if scenario == "hard" and source["id"] == "warehouse":
                record.update(size_bytes=0, result="failed", error_code="AUTH_FAILED",
                              error_message="530 Login incorrect for user svc_warehouse")
            if scenario == "unusual" and name.startswith("webshop_orders"):
                record["size_bytes"] = usual_size // 10
            records.append(record)
    return {"day": day, "check_time": now.isoformat(), "scenario": scenario, "pushing": False,
            "records": records, "history": history}


def save(data):
    RECORDS.parent.mkdir(exist_ok=True)
    RECORDS.write_text(json.dumps(data, indent=2), encoding="utf-8")


if __name__ == "__main__":
    chosen = sys.argv[1] if len(sys.argv) > 1 else "normal"
    if chosen not in SCENARIOS:
        sys.exit(f"Choose one of: {', '.join(SCENARIOS)}")
    save(generate(chosen))
    print(f"Wrote {RECORDS} ({chosen})")
