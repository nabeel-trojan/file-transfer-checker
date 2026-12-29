"""DEMO ONLY. Makes the events that the puller, processor and delivery services would send. All data is fake.
The real behaviour of each file is written here. The tracker never reads this file: it has to learn it from the events."""
import random, uuid
from collections import namedtuple
from datetime import date, datetime, timedelta, timezone

F = namedtuple("F", "id source destination name out arrives spread kb process deliver days shift", defaults=(tuple(range(7)), 0))
WEEKDAYS = (0, 1, 2, 3, 4)
NEW_FILE_DAYS = 6  # LOYALTY is a new file, so the tracker should say "still learning"
FILES = [
    F("sales_1", "Store sales", "Data warehouse", "SALES_{date}_01.csv", "SALES_{date}_01.csv", "05:15", 6, 5200, 12, 4),
    F("sales_2", "Store sales", "Data warehouse", "SALES_{date}_02.csv", "SALES_{date}_02.csv", "05:20", 6, 4800, 12, 4),
    F("payroll", "Payroll", "Bank gateway", "PAY_{date}.csv", "PAYROLL_{date}.xml", "05:50", 4, 900, 5, 2, WEEKDAYS),
    F("payroll_adj", "Payroll", "Bank gateway", "PAYADJ_{date}.csv", "PAYADJ_{date}.xml", "06:20", 4, 60, 2, 2, WEEKDAYS),
    F("bank_stmt", "Bank", "Finance ledger", "STMT_{date}.txt", "STMT_{date}.txt", "06:50", 3, 340, 3, 2, tuple(range(7)), 1),
    F("fx_rates", "Bank", "Finance ledger", "FXRATES_{date}.csv", "FXRATES_{date}.csv", "07:45", 2, 24, 1, 1),
    F("stock", "Warehouse", "Web shop", "STOCK_{date}.csv", "STOCK_{date}.csv", "07:20", 5, 1500, 6, 3),
    F("picks", "Warehouse", "Delivery planning", "PICKS_{date}.csv", "PICKS_{date}.csv", "07:25", 5, 700, 4, 2),
    F("shipments", "Warehouse", "Customer portal", "SHIP_{date}.csv", "SHIPMENTS_{date}.json", "07:30", 5, 420, 4, 2),
    F("returns", "Warehouse", "Refunds", "RETURNS_{date}.csv", "RETURNS_{date}.csv", "07:35", 5, 110, 3, 2),
    F("pallets", "Warehouse", "Delivery planning", "PALLETS_{date}.csv", "PALLETS_{date}.csv", "07:40", 5, 260, 3, 2),
    F("orders", "Web orders", "Warehouse system", "ORDERS_{date}.json", "ORDERS_{date}.csv", "08:20", 4, 800, 4, 2),
    F("customers", "Web orders", "Warehouse system", "CUSTOMERS_{date}.json", "CUSTOMERS_{date}.csv", "08:40", 4, 300, 3, 2),
    F("prices", "Suppliers", "Purchasing", "PRICES_{date}.xlsx", "PRICES_{date}.csv", "09:15", 9, 650, 6, 2, WEEKDAYS),
    F("loyalty", "Web orders", "Data warehouse", "LOYALTY_{date}.csv", "LOYALTY_{date}.csv", "10:00", 5, 90, 2, 1),
    F("invoices", "Suppliers", "Accounts payable", "INVOICES_{date}.zip", "INVOICES_{date}.csv", "13:40", 8, 2400, 9, 3, WEEKDAYS),
]
WAREHOUSE = [f.id for f in FILES if f.source == "Warehouse"]

# fault -> the answer the tracker must give: (status, stage, cause). Only the tests use this.
TRUTH = {
    "ok": ("on_time", None, None), "retry_ok": ("on_time", None, None), "deliver_retry": ("on_time", None, None),
    "missing": ("missing", "pull", "never_arrived"), "late": ("late", "pull", "arrived_late"),
    "not_ready": ("missing", "pull", "source_not_ready"), "wrong_date": ("missing", "pull", "wrong_date"),
    "login": ("failed", "pull", "login"), "network": ("failed", "pull", "connection"),
    "empty": ("failed", "pull", "empty"), "small": ("failed", "pull", "too_small"),
    "process_error": ("failed", "process", "process_error"), "process_stuck": ("failed", "process", "process_stuck"),
    "process_never": ("failed", "process", "process_not_started"), "process_slow": ("late", "process", "process_slow"),
    "deliver_error": ("failed", "deliver", "connection"), "deliver_partial": ("failed", "deliver", "size_mismatch"),
    "deliver_never": ("failed", "deliver", "deliver_not_started"), "deliver_slow": ("late", "deliver", "deliver_slow"),
}
CASES = {
    "normal": ("Normal day", "Everything works. One failed try is repaired by a retry, so there is no false alarm.", {"payroll_adj": "deliver_retry"}),
    "easy": ("Easy: missing file", "The bank statement never arrives.", {"bank_stmt": "missing"}),
    "medium": ("Medium: late and empty", "One file is late and another has 0 bytes.", {"orders": "late", "payroll": "empty"}),
    "hard": ("Hard: one source fails", "Every Warehouse file fails with the same login error.", {i: "login" for i in WAREHOUSE}),
    "stuck": ("Stuck: processor stops", "The processor stops at 07:30. Files are pulled but go no further.", {}),
}
PROCESSOR_STOPS = "07:30"


def make_day(day, faults=None, offset=4, seed=0, processor_stops=None):
    """All events of one day, in time order, as they would be saved in Elastic."""
    tz, faults, out = timezone(timedelta(hours=offset)), faults or {}, []
    at = lambda hhmm: datetime(day.year, day.month, day.day, *map(int, hhmm.split(":")), tzinfo=tz)
    stop = at(processor_stops) if processor_stops else None
    for f in FILES:
        if day.weekday() not in f.days:
            continue
        rnd = random.Random(f"{day}{f.id}{seed}")  # the same day always gives the same events
        fault = faults.get(f.id, "ok")
        uid = str(uuid.UUID(int=rnd.getrandbits(128), version=4))
        on = day - timedelta(days=f.shift + (1 if fault == "wrong_date" else 0))
        name, outname = (n.replace("{date}", f"{on:%Y%m%d}") for n in (f.name, f.out))
        near = lambda mid, dev: max(mid - 2.2 * dev, min(mid + 2.2 * dev, rnd.gauss(mid, dev)))
        size = int(near(f.kb, f.kb * .08) * 1024)
        t = at(f.arrives) + timedelta(minutes=near(0, f.spread / 2))
        work, send = (timedelta(minutes=max(.4, near(m, m * .15))) for m in (f.process, f.deliver))

        def ev(when, stage, event, file, message, size=None):
            out.append({"@timestamp": when.astimezone(timezone.utc).isoformat(timespec="milliseconds"), "uuid": uid, "service": stage + "-service",
                        "source": f.source, "destination": f.destination, "file": file, "stage": stage, "event": event,
                        "message": message, "bytes": size, "demo": True})

        if fault == "missing":
            continue
        if fault in ("login", "network", "not_ready"):
            msg = {"login": "SFTP login failed: Permission denied (publickey)", "network": "SFTP connect timed out after 30s",
                   "not_ready": "No such file on source: " + name}[fault]
            for i in range(3):
                ev(t + timedelta(minutes=5 * i), "pull", "error", name, msg)
            continue
        if fault == "retry_ok":
            ev(t - timedelta(minutes=3), "pull", "error", name, "Connection reset by peer")
        if fault == "late":
            t += timedelta(minutes=55)
        size = {"empty": 0, "small": size // 8}.get(fault, size)
        ev(t, "pull", "success", name, "Copied from SFTP to S3", size)
        if fault in ("empty", "small", "process_never"):
            continue
        t += timedelta(seconds=5)
        if stop and t >= stop:
            continue
        ev(t, "process", "start", name, "Processing started")
        t += work + (timedelta(minutes=45) if fault == "process_slow" else timedelta())
        if fault == "process_stuck" or (stop and t >= stop):
            continue
        if fault == "process_error":
            ev(t, "process", "error", name, "Row 4182: expected 12 columns, found 11")
            continue
        osize = int(size * rnd.uniform(.6, .9))
        ev(t, "process", "success", outname, "Processed file saved to S3", osize)
        if fault == "deliver_never":
            continue
        if fault == "deliver_error":
            for i in range(3):
                ev(t + send + timedelta(minutes=2 * i), "deliver", "error", outname, "SFTP connection refused by destination")
            continue
        if fault == "deliver_retry":
            ev(t + send, "deliver", "error", outname, "Connection reset by peer")
            send += timedelta(minutes=1)
        t += send + (timedelta(minutes=40) if fault == "deliver_slow" else timedelta())
        ev(t, "deliver", "success", outname, "Copied from S3 to destination SFTP", osize // 2 if fault == "deliver_partial" else osize)
    return sorted(out, key=lambda e: e["@timestamp"])


def make_case(name, day, offset=4):
    return make_day(day, CASES[name][2], offset, processor_stops=PROCESSOR_STOPS if name == "stuck" else None)


def make_history(end, days=42, offset=4, seed=1):
    """Past events with small natural differences, and a few bad days as in real life."""
    rnd, out = random.Random(f"{seed}{end}"), []
    for n in range(days, 0, -1):
        faults = {f.id: rnd.choice(("late", "login", "empty", "missing", "process_error", "deliver_error")) for f in FILES if rnd.random() < .05}
        if n > NEW_FILE_DAYS:
            faults["loyalty"] = "missing"
        out += make_day(end - timedelta(days=n), faults, offset, seed)
    return out
