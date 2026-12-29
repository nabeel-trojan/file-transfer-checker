"""The tracker: checks again and again, serves the status page and sends one alert per problem.
Run: python3 server.py     then open http://localhost:8080
It only reads Elastic. For the demo, run ../demo/demo.py instead."""
import json, os, sys, threading, time, urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from checker import check_day
from explain import add_texts, ask, cache_key, tasks
from learn_patterns import learn
from page import PAGE, render_day, render_learned
from sources import midnight, read_events

HERE = Path(__file__).resolve().parent


def load_config():
    return json.loads((HERE / "config.json").read_text(encoding="utf-8"))


class Monitor:
    def __init__(self, cfg, clock=None):
        """clock gives the current time. The demo passes its own."""
        self.cfg, self.tz = cfg, timezone(timedelta(hours=cfg["utc_offset_hours"]))
        self.clock = clock or (lambda: datetime.now(self.tz))
        self.lock, self.check_lock = threading.Lock(), threading.Lock()
        self.rules, self.learned_for, self.rep = [], None, None
        self.open, self.alerts, self.alert_day = {}, [], None
        self.ai_error, self.ai_wake, self.prepare = None, threading.Event(), []
        self.changing = False  # True while a demo day plays: a day summary would be out of date before it is written
        self.cache_file = HERE / "output" / "ai_cache.json"
        try:
            self.cache = json.loads(self.cache_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.cache = {}

    def learn(self, day):
        end = midnight(self.cfg, day)
        self.rules = learn(read_events(self.cfg, end - timedelta(days=self.cfg["history_days"]), end),
                           self.cfg["utc_offset_hours"], self.cfg["overrides"])
        self.learned_for = day

    def check(self):
        with self.check_lock:
            now = self.clock()
            try:
                if self.learned_for != now.date():  # once a day, so new habits are picked up
                    self.learn(now.date())
                start = midnight(self.cfg, now.date())
                events = read_events(self.cfg, start, start + timedelta(days=1))
            except Exception as e:  # any failure means "no evidence"; it is shown, never hidden
                print(f"Could not read Elastic: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
                events = None
            rep = check_day(self.cfg, self.rules, now.date(), now, events)
            with self.lock:
                self.rep = rep
                self.alert(rep)
        self.ai_wake.set()

    def alert(self, rep):
        """One alert when a problem starts or changes, and one when it is solved."""
        if self.alert_day != rep["day"]:
            self.open, self.alerts, self.alert_day = {}, [], rep["day"]
        add_texts(self.cfg, rep, self.cache)
        now, clock = {}, rep["now"][11:16]
        for p in rep["problems"]:
            for name in p["files"]:
                now[name] = (p["status"], p["stage"])
            new = [n for n in p["files"] if self.open.get(n) != now[n]]
            if new:
                what = new[0] if len(new) == 1 else f"{len(new)} files"
                self.send(clock, f"{p['status'].upper()}: {what} from {p['source']} at {p['stage']}. Next step: {p['next_step']}")
        done = [f["file"] for f in rep["files"] if f["status"] == "on_time" and f["file"] in self.open]
        for name in done:
            self.send(clock, f"SOLVED: {name} was delivered.")
        # Keep files that are only waiting for a retry, so the same problem is not announced twice.
        self.open = {**{k: v for k, v in self.open.items() if k not in done}, **now}

    def send(self, clock, text):
        self.alerts = (self.alerts + [{"time": clock, "text": text}])[-50:]
        url = self.cfg["webhook_url"]
        if url:
            threading.Thread(target=post, args=(url, text), daemon=True).start()

    def reset_alerts(self):
        with self.lock:
            self.alert_day = None

    def check_forever(self):
        while True:
            began = time.monotonic()
            try:
                self.check()
            except Exception as e:  # keep monitoring; the page warns when checks stop
                print(f"CHECK FAILED: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            time.sleep(max(1, self.cfg["check_every_sec"] - (time.monotonic() - began)))

    def next_task(self):
        with self.lock:
            for rep in ([self.rep] if self.rep else []) + self.prepare:  # what is on the page goes first
                for item, prompt, fields in tasks(rep):
                    if cache_key(self.cfg, prompt) not in self.cache and not (item == "_summary" and rep is self.rep and self.changing):
                        return prompt, fields

    def explain_forever(self):
        """One AI call at a time, because a laptop cannot do more. The page shows standard text until then."""
        bad = {}
        while True:
            job = self.next_task()
            if not job:
                self.ai_wake.wait(5)
                self.ai_wake.clear()
                continue
            key = cache_key(self.cfg, job[0])
            try:
                answer = ask(self.cfg, *job)
                self.ai_error = None
            except OSError as e:  # server off, model missing or timeout
                self.ai_error = f"{type(e).__name__}: {e}"
                time.sleep(20)
                continue
            except (ValueError, KeyError, TypeError) as e:
                bad[key] = bad.get(key, 0) + 1
                print(f"AI answer not usable ({e})", file=sys.stderr, flush=True)
                if bad[key] < 2:
                    continue
                answer = None  # stop asking; the standard text stays
            with self.lock:
                self.cache[key] = answer
                self.cache_file.parent.mkdir(exist_ok=True)
                tmp = self.cache_file.with_suffix(".tmp")
                tmp.write_text(json.dumps({k: v for k, v in self.cache.items() if v}, indent=1), encoding="utf-8")
                os.replace(tmp, self.cache_file)

    def page(self):
        with self.lock:
            if not self.rep:
                return {"ready": False}
            rep = add_texts(self.cfg, self.rep, self.cache)
            waiting = any(cache_key(self.cfg, p) not in self.cache for _, p, _ in tasks(rep))
            return {"ready": True, "day": render_day(rep, self.alerts, waiting, self.ai_error), "learned": render_learned(self.rules, self.cfg["history_days"]),
                    "files": [f["file"] for f in rep["files"] if f["uuid"]]}

    def report(self):
        with self.lock:
            return {**add_texts(self.cfg, self.rep, self.cache), "learned": self.rules} if self.rep else {}


def post(url, text):
    try:
        req = urllib.request.Request(url, json.dumps({"text": text}).encode(), {"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=15).close()
    except OSError as e:
        print(f"Alert not delivered: {e}", file=sys.stderr, flush=True)


def serve(monitor, demo=None):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, body, kind="application/json", code=200):
            body = body.encode() if isinstance(body, str) else json.dumps(body, default=str).encode()
            self.send_response(code)
            for k, v in (("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(body))), ("Cache-Control", "no-store")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/":
                self.reply(PAGE, "text/html")
            elif self.path == "/api/page":
                self.reply({**monitor.page(), "demo": demo.state() if demo else None})
            elif self.path == "/api/report":
                self.reply(monitor.report())
            else:
                self.reply({"error": "not found"}, code=404)

        def do_POST(self):
            # Asking for JSON stops other web pages from pressing the demo buttons.
            if not demo or self.path != "/api/demo" or self.headers.get("Content-Type") != "application/json":
                return self.reply({"error": "not found"}, code=404)
            try:
                demo.handle(json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)))))
            except (ValueError, KeyError, TypeError) as e:
                return self.reply({"error": str(e)}, code=400)
            except OSError as e:
                return self.reply({"error": f"Elastic: {e}"}, code=502)
            self.reply({"ok": True})

        def log_message(self, *args):
            pass

    for job in (monitor.check_forever, monitor.explain_forever):
        threading.Thread(target=job, daemon=True).start()
    port = monitor.cfg["port"]
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Open http://localhost:{port}   (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    serve(Monitor(load_config()))
