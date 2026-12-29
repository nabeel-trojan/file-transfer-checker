"""File push demo: copies real (fake-content) files from one folder to another and records each copy.

data/push/outbox   files waiting in each source system
data/push/arrived  files after the push
The demo clock jumps from file to file, so a whole morning plays in seconds.
A rejected login is simulated: the file stays in the outbox and the error is recorded.
"""
import shutil
import time

from generate_records import CHECK_TIME, HERE, at, generate

FOLDER = HERE / "data" / "push"
PAUSE = 0.7  # seconds between files


def push_all(scenario, start, update):
    """start(data) saves the empty day. update(change) applies a change, and returns False to stop."""
    plan = generate(scenario)
    shutil.rmtree(FOLDER, ignore_errors=True)
    for record in plan["records"]:
        outbox = FOLDER / "outbox" / record["source"]
        outbox.mkdir(parents=True, exist_ok=True)
        (outbox / record["file"]).write_bytes(b"x" * record["size_bytes"])

    start({**plan, "records": [], "pushing": True, "check_time": at(plan["day"], "05:30").isoformat()})
    for record in sorted(plan["records"], key=lambda r: r["time"]):
        time.sleep(PAUSE)
        if record["result"] == "ok":
            arrived = FOLDER / "arrived" / record["source"]
            arrived.mkdir(parents=True, exist_ok=True)
            copy = shutil.copyfile(FOLDER / "outbox" / record["source"] / record["file"], arrived / record["file"])
            record = {**record, "size_bytes": copy.stat().st_size}

        def add(data, record=record):
            data["records"].append(record)
            data["check_time"] = record["time"]
        if not update(add):
            return
    time.sleep(PAUSE)
    update(lambda data: data.update(pushing=False, check_time=at(plan["day"], CHECK_TIME).isoformat()))
