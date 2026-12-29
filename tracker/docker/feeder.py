"""DEV ONLY. Plays a short test day into the dev S3 and Elastic: files arrive, get processed and pushed, and some fail.
It empties the dev bucket and dev log index first, so it refuses to run against any other address."""
import json, os, sys, time, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
import boto3

S3_URL, ES_URL = os.environ["S3_URL"], os.environ["ES_URL"]
BUCKET, INDEX = "file-transfer", "file-transfer-logs"
SHARED, READY = Path(os.environ.get("SHARED", "/shared")), Path("/tmp/ready")
SCENARIO = {"store_sales": "output_missing", "payroll": "wrong_date", "payroll_adj": "push_retry", "bank_stmt": "ok", "stock": "ok",
            "fx_rates": "late", "web_orders": "process_stuck", "shipments": "push_error", "supplier_price": "auth", "supplier_inv": "ok"}

for u in (S3_URL, ES_URL):
    if urlparse(u).hostname not in ("s3", "elasticsearch", "localhost", "127.0.0.1"):
        sys.exit(f"Refusing to run: {u} is not a dev address.")
READY.unlink(missing_ok=True)
s3 = boto3.client("s3", endpoint_url=S3_URL, region_name="us-east-1")


def es(method, path, body=None):
    req = urllib.request.Request(ES_URL + path, json.dumps(body).encode() if body is not None else None, {"Content-Type": "application/json"}, method=method)
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=30) as r:
        return json.load(r)


def wait(name, fn, tries=60):
    for _ in range(tries):
        try:
            return fn()
        except Exception as e:
            err = e
            print(f"Waiting for {name}...", flush=True)
            time.sleep(3)
    sys.exit(f"{name} did not start: {err}")


def log(stage, event, file=None, message="", **extra):
    doc = {"@timestamp": datetime.now(timezone.utc).isoformat(), "stage": stage, "event": event, "message": message, **extra}
    if file:
        doc["file"] = file
        print(f"{datetime.now(tz):%H:%M:%S} {stage:8}{event:8}{file}  {message}", flush=True)
    es("POST", f"/{INDEX}/_doc", doc)


def put(key, size):
    s3.put_object(Bucket=BUCKET, Key=key, Body=b"x" * size)


wait("Elastic", lambda: es("GET", "/_cluster/health?wait_for_status=yellow&timeout=5s"))
wait("S3", s3.list_buckets)
if BUCKET not in [b["Name"] for b in s3.list_buckets()["Buckets"]]:
    s3.create_bucket(Bucket=BUCKET)
for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET):
    for o in page.get("Contents", []):
        s3.delete_object(Bucket=BUCKET, Key=o["Key"])
try:
    es("DELETE", "/" + INDEX)
except urllib.error.HTTPError as e:
    if e.code != 404:
        raise
kw = {"type": "keyword"}
es("PUT", "/" + INDEX, {"settings": {"number_of_replicas": 0, "refresh_interval": "1s"}, "mappings": {"properties": {
    "@timestamp": {"type": "date"}, "stage": kw, "event": kw, "file": kw, "outputs": kw, "message": {"type": "text"}, "bytes": {"type": "long"}}}})

# Use the sample file list, but squeeze its times into the next few minutes.
cfg = json.loads(Path("config.json").read_text(encoding="utf-8"))
tz = timezone(timedelta(hours=cfg["utc_offset_hours"]))
while (now := datetime.now(tz)).hour == 23 and now.minute > 40:
    print("Too close to midnight for a test day. Waiting.", flush=True)
    time.sleep(60)
start = now.replace(second=0, microsecond=0) + timedelta(minutes=3)
cfg["files"].sort(key=lambda f: f["due"])
events, d = [], f"{start:%Y%m%d}"


def plan(f, due, sc):
    name, outs = f["input"].replace("{date}", d), [o.replace("{date}", d) for o in f["outputs"]]
    size = f["min_kb"] * 1024 * 2
    add = lambda sec, fn, *a, **k: events.append((due + timedelta(seconds=sec), len(events), fn, a, k))
    if sc in ("wrong_date", "auth"):
        if sc == "wrong_date":
            add(-40, put, "inbound/" + f["input"].replace("{date}", f"{start - timedelta(days=1):%Y%m%d}"), size)
        for s in (-38, -10, 20):
            add(s, log, "fetch", "error", name, "SFTP login failed: Permission denied (publickey)" if sc == "auth" else "No such file on source: " + name)
        return
    t = 110 if sc == "late" else -40
    add(t, put, "inbound/" + name, size)
    add(t + 1, log, "fetch", "success", name, "Downloaded to S3", bytes=size)
    add(t + 5, log, "process", "start", name, "Processing started")
    if sc == "process_stuck":
        return
    made = outs[:-1] if sc == "output_missing" else outs
    osize = size // (2 * len(outs))
    for o in made:
        add(t + 24, put, "outbound/" + o, osize)
    add(t + 25, log, "process", "success", name, f"Created {len(made)} file(s)", outputs=made)
    for o in made:
        if sc in ("push_error", "push_retry"):
            add(t + 35, log, "push", "error", o, "SFTP connection refused by destination")
        if sc != "push_error":
            add(t + (110 if sc == "push_retry" else 45), log, "push", "success", o, "Uploaded to destination", bytes=osize)


for i, f in enumerate(cfg["files"]):
    due = start + timedelta(minutes=i // 2)
    f.update(due=f"{due:%H:%M}", grace_min=1, process_max_min=2, push_max_min=2, days=[0, 1, 2, 3, 4, 5, 6])
    plan(f, due, SCENARIO[f["id"]])
cfg.update(data_source="real", log_max_age_min=5)
cfg["live"].update(check_every_sec=15, webhook_url="")
cfg["s3"].update(bucket=BUCKET, inbound_prefix="inbound/", outbound_prefix="outbound/", region="us-east-1", endpoint_url=S3_URL)
cfg["elastic"].update(url=ES_URL, index=INDEX, ca_file="")
cfg["ollama"].update(url=os.environ["OLLAMA_URL"], model=os.environ["OLLAMA_MODEL"])
log("monitor", "heartbeat")
SHARED.mkdir(exist_ok=True)
(SHARED / "config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
READY.touch()
print(f"Test day runs from now to about {start + timedelta(minutes=8):%H:%M}.", flush=True)

events.sort(key=lambda e: e[:2])
beat, told = time.monotonic(), False
while True:
    while events and events[0][0] <= datetime.now(tz):
        _, _, fn, a, k = events.pop(0)
        fn(*a, **k)
    if not events and not told:
        told = True
        print("All test files sent. Logs stay alive until you stop the stack.", flush=True)
    if time.monotonic() - beat > 30:
        log("monitor", "heartbeat")
        beat = time.monotonic()
    time.sleep(1)
