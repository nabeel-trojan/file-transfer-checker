"""Reads S3 and Elastic. Read-only: nothing here writes, moves or deletes.
Set "data_source" to "real" in config.json to use the real systems."""
import base64, json, os, ssl, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path


def read_s3(cfg, day):
    import boto3  # only needed for real data: pip install boto3
    c = cfg["s3"]
    client = boto3.client("s3", region_name=c["region"] or None, endpoint_url=c["endpoint_url"] or None)
    start = _midnight(cfg, day) - timedelta(days=1)
    out = []
    for kind in ("inbound", "outbound"):
        for page in client.get_paginator("list_objects_v2").paginate(Bucket=c["bucket"], Prefix=c[kind + "_prefix"]):
            for o in page.get("Contents", []):
                if o["LastModified"] >= start and not o["Key"].endswith("/"):
                    out.append({"key": f"{kind}/{o['Key'].split('/')[-1]}", "size": o["Size"], "last_modified": o["LastModified"].isoformat()})
    return out


def read_elastic(cfg, day):
    """Reads the day's logs, page by page. The API key comes from the ELASTIC_API_KEY variable, never from a file."""
    c, F = cfg["elastic"], cfg["elastic"]["fields"]
    start = _midnight(cfg, day)
    pit = _call(c, "POST", f"/{c['index']}/_pit?keep_alive=2m")["id"]
    out, after = [], None
    try:
        while True:
            body = {"size": 5000, "pit": {"id": pit, "keep_alive": "2m"}, "_source": list(F.values()), "sort": [{F["time"]: "asc"}],
                    "query": {"range": {F["time"]: {"gte": start.isoformat(), "lt": (start + timedelta(days=1)).isoformat()}}}}
            if after:
                body["search_after"] = after
            res = _call(c, "POST", "/_search", body)
            if res.get("timed_out") or res.get("_shards", {}).get("failed"):
                raise OSError("Elastic returned only part of the logs")
            hits, pit = res["hits"]["hits"], res.get("pit_id", pit)
            out += [_log(c, h["_source"]) for h in hits]
            if len(hits) < 5000:
                return out
            after = hits[-1]["sort"]
    finally:
        try:
            _call(c, "DELETE", "/_pit", {"id": pit})  # closes our search session only
        except OSError:
            pass


def _log(c, src):
    def get(name):
        path = c["fields"][name]
        if path in src:
            return src[path]
        v = src
        for part in path.split("."):
            v = v.get(part) if isinstance(v, dict) else None
        return v
    stages = {str(v): k for k, v in c["stage_values"].items()}
    events = {str(v): k for k, v in c["event_values"].items()}
    file = get("file")
    size = get("bytes")
    return {"@timestamp": get("time"), "stage": stages.get(str(get("stage"))), "event": events.get(str(get("event"))),
            "file": str(file).replace("\\", "/").split("/")[-1] if file else None, "message": str(get("message") or ""),
            "bytes": int(size) if size is not None else None}


def _call(c, method, path, body=None):
    headers = {"Content-Type": "application/json"}
    if os.environ.get("ELASTIC_API_KEY"):
        headers["Authorization"] = "ApiKey " + os.environ["ELASTIC_API_KEY"]
    req = urllib.request.Request(c["url"].rstrip("/") + path, json.dumps(body).encode() if body else None, headers, method=method)
    handlers = [urllib.request.ProxyHandler({})]
    if c["url"].startswith("https"):
        handlers.append(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=c["ca_file"] or None)))
    with urllib.request.build_opener(*handlers).open(req, timeout=60) as r:
        return json.load(r)


def _midnight(cfg, day):
    return datetime(day.year, day.month, day.day, tzinfo=timezone(timedelta(hours=cfg["utc_offset_hours"])))


def read_all(cfg, day):
    """Returns (s3, logs, errors). A source that cannot be read is None, which the rules report as Unknown."""
    if cfg["data_source"] == "fake":
        import fake_data
        return (*fake_data.make_day(cfg, day, fake_data.DEMO), [])
    out, errors = {}, []
    # Logs first: a file named in a success log is then already in the S3 list we read next.
    for name, fn in (("Elastic", read_elastic), ("S3", read_s3)):
        try:
            out[name] = fn(cfg, day)
        except Exception as e:  # any failure means "no evidence"; it is shown and alerted, never hidden
            out[name] = None
            errors.append(f"{name}: {type(e).__name__}: {e}")
    return out["S3"], out["Elastic"], errors
