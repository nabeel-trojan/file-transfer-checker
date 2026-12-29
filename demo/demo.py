"""DEMO ONLY. Loads fake history into the local Elastic, then starts the tracker with demo buttons.
  docker compose up -d
  python3 demo/demo.py          then open http://localhost:8080
It plays the part of the services and the events handler. The tracker itself only reads Elastic.
It replaces the demo index each time it starts, so it refuses any Elastic that is not on this computer."""
import json, sys, threading, time, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tracker"))
import demo_events as fake
from checker import check_day
from learn_patterns import learn
from server import Monitor, load_config, serve
from sources import event, midnight

CHECK_AT, PLAY_FROM = 12, 5     # demo clock, in hours
MIN_PER_TICK, TICK_SEC = 6, 1   # playing 05:00 to 12:00 takes about 70 seconds


class Demo:
    def __init__(self, cfg):
        c = cfg["elastic"]
        if urlparse(c["url"]).hostname not in ("localhost", "127.0.0.1"):
            sys.exit(f"Refusing to run: {c['url']} is not on this computer.")
        self.cfg, self.url, self.index = cfg, c["url"].rstrip("/"), c["index"]
        self.offset = cfg["utc_offset_hours"]
        self.day = datetime.now(timezone(timedelta(hours=self.offset))).date()
        while self.day.weekday() > 4:  # some files do not come at the weekend, so show the last working day
            self.day -= timedelta(days=1)
        self.now = midnight(cfg, self.day) + timedelta(hours=CHECK_AT)
        self.name, self.run, self.playing, self.removed = "normal", 0, False, set()
        self.lock = threading.RLock()  # guards everything above and the writes to Elastic

    def es(self, method, path, body=None, lines=None):
        data = "".join(json.dumps(x) + "\n" for x in lines).encode() if lines else json.dumps(body).encode() if body else None
        req = urllib.request.Request(self.url + path, data, {"Content-Type": "application/x-ndjson" if lines else "application/json"}, method=method)
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=60) as r:
            return json.load(r)

    def wait(self):
        for i in range(60):
            try:
                return self.es("GET", "/_cluster/health?wait_for_status=yellow&timeout=5s")
            except OSError:
                print("Waiting for Elastic...", flush=True)
                time.sleep(3)
        sys.exit("Elastic did not start. Run: docker compose up -d")

    def add(self, events):
        if events:
            res = self.es("POST", f"/{self.index}/_bulk?refresh=true", lines=[x for e in events for x in ({"index": {}}, e)])
            if res["errors"]:
                raise OSError("Elastic refused some events")

    def seed(self):
        try:
            self.es("DELETE", "/" + self.index)
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
        kw = {"type": "keyword"}
        self.es("PUT", "/" + self.index, {"settings": {"number_of_replicas": 0}, "mappings": {"properties": {
            "@timestamp": {"type": "date"}, "uuid": kw, "service": kw, "source": kw, "destination": kw, "file": kw, "stage": kw,
            "event": kw, "message": {"type": "text"}, "bytes": {"type": "long"}, "demo": {"type": "boolean"}}}})
        history = fake.make_history(self.day, self.cfg["history_days"], self.offset)
        self.add(history)
        print(f"Loaded {len(history)} past events ({self.cfg['history_days']} days) into Elastic.", flush=True)

    def delete(self, query):
        self.es("POST", f"/{self.index}/_delete_by_query?refresh=true&conflicts=proceed", {"query": query})

    def clear_today(self):
        self.delete({"range": {"@timestamp": {"gte": midnight(self.cfg, self.day).isoformat()}}})

    def upto(self, events, start, end):
        return [e for e in events if start < datetime.fromisoformat(e["@timestamp"]) <= end and e["uuid"] not in self.removed]

    def begin(self, name, playing):
        self.run += 1
        self.name, self.playing, self.removed = name, playing, set()
        self.monitor.changing = playing
        self.clear_today()
        self.monitor.reset_alerts()

    def load(self, name):
        events = fake.make_case(name, self.day, self.offset)  # refuses an unknown name before anything changes
        with self.lock:
            self.begin(name, False)
            start = midnight(self.cfg, self.day)
            self.now = start + timedelta(hours=CHECK_AT)
            self.add(self.upto(events, start, self.now))
        self.monitor.check()

    def play(self):
        with self.lock:
            self.begin(self.name, True)
            mine, events = self.run, fake.make_case(self.name, self.day, self.offset)
            self.now = midnight(self.cfg, self.day) + timedelta(hours=PLAY_FROM)
        self.monitor.check()
        threading.Thread(target=self.tick, args=(mine, events), daemon=True).start()

    def tick(self, mine, events):
        """Sends each event to Elastic when the demo clock reaches its time."""
        end = midnight(self.cfg, self.day) + timedelta(hours=CHECK_AT)
        try:
            while self.now < end:
                time.sleep(TICK_SEC)
                with self.lock:
                    if mine != self.run:
                        return
                    later = min(self.now + timedelta(minutes=MIN_PER_TICK), end)
                    self.add(self.upto(events, self.now, later))
                    self.now = later
                self.monitor.check()
        finally:
            with self.lock:
                if mine == self.run:
                    self.playing = self.monitor.changing = False
            self.monitor.ai_wake.set()

    def remove(self, file):
        with self.lock:
            f = next((f for f in self.monitor.report()["files"] if f["file"] == file and f["uuid"]), None)
            if not f:
                raise ValueError("That file has not arrived yet.")
            self.removed.add(f["uuid"])
            self.delete({"term": {"uuid": f["uuid"]}})
        self.monitor.check()

    def handle(self, body):
        if body["action"] == "load":
            self.load(body["name"])
        elif body["action"] == "play":
            self.play()
        elif body["action"] == "remove":
            self.remove(body["file"])
        else:
            raise ValueError("Unknown action")

    def state(self):
        return {"cases": [{"id": k, "label": v[0], "about": v[1]} for k, v in fake.CASES.items()],
                "name": self.name, "playing": self.playing, "note": fake.CASES[self.name][1]}

    def reports(self):
        """Every demo case, checked in memory, so the AI texts can be written before the demo starts."""
        read = lambda events: [event(self.cfg["elastic"], e) for e in events]
        rules = learn(read(fake.make_history(self.day, self.cfg["history_days"], self.offset)), self.offset, self.cfg["overrides"])
        now = midnight(self.cfg, self.day) + timedelta(hours=CHECK_AT)
        return [check_day(self.cfg, rules, self.day, now, read(fake.make_case(n, self.day, self.offset))) for n in fake.CASES]


if __name__ == "__main__":
    cfg = load_config()
    cfg["webhook_url"] = ""  # never send demo alerts to real people
    demo = Demo(cfg)
    demo.monitor = Monitor(cfg, clock=lambda: demo.now)
    demo.wait()
    demo.seed()
    demo.load("normal")
    demo.monitor.prepare = demo.reports()
    print("The AI is writing its texts for the demo cases in the background. Texts from earlier runs today are reused.", flush=True)
    serve(demo.monitor, demo)
