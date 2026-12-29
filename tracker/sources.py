"""Reads events from Elastic. Read-only: nothing here writes or deletes."""
import json, os, ssl, urllib.request
from datetime import datetime, timedelta, timezone
from learn_patterns import parse


def read_events(cfg, start, end):
    """All events with start <= time < end, page by page. The API key comes from ELASTIC_API_KEY, never from a file."""
    c, F = cfg["elastic"], cfg["elastic"]["fields"]
    pit = _call(c, "POST", f"/{c['index']}/_pit?keep_alive=2m")["id"]
    out, after = [], None
    try:
        while True:
            body = {"size": 5000, "pit": {"id": pit, "keep_alive": "2m"}, "_source": list(F.values()), "sort": [{F["time"]: "asc"}],
                    "query": {"range": {F["time"]: {"gte": start.isoformat(), "lt": end.isoformat()}}}}
            if after:
                body["search_after"] = after
            res = _call(c, "POST", "/_search", body)
            if res.get("timed_out") or res.get("_shards", {}).get("failed"):
                raise OSError("Elastic returned only part of the events")
            hits, pit = res["hits"]["hits"], res.get("pit_id", pit)
            out += [event(c, h["_source"]) for h in hits]
            if len(hits) < 5000:
                return out
            after = hits[-1]["sort"]
    finally:
        try:
            _call(c, "DELETE", "/_pit", {"id": pit})  # closes our search session only
        except OSError:
            pass


def event(c, src):
    """Turns one Elastic record into our own field names, using the mapping in config.json."""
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
    size = get("bytes")
    return {"t": parse(get("time")), "uuid": get("uuid"), "source": str(get("source") or "Unknown source"), "destination": get("destination"),
            "file": str(get("file") or "").replace("\\", "/").split("/")[-1], "stage": stages.get(str(get("stage"))),
            "event": events.get(str(get("event"))), "message": str(get("message") or ""), "bytes": int(size) if size is not None else None}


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


def midnight(cfg, day):
    return datetime(day.year, day.month, day.day, tzinfo=timezone(timedelta(hours=cfg["utc_offset_hours"])))
