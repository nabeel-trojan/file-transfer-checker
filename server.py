"""Status page. Run: python server.py  then open http://localhost:8000"""
import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import explain
from checker import check
from generate_records import EXPECTED, HERE, RECORDS, SCENARIOS, generate, save
from push_demo import push_all

lock = threading.Lock()     # guards the records file and run_number
ai_lock = threading.Lock()  # one AI call at a time, because a laptop cannot do more
answers = {}                # AI answers already given, by the facts they explain
run_number = 0              # goes up when a new case starts, which stops an older push


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def current_status():
    with lock:
        data = read_json(RECORDS)
    status = check(read_json(EXPECTED), data)
    status["version"] = fingerprint(status)
    return status


def answer_for(status, item):
    """item is a problem id or "summary". Call this with ai_lock held."""
    if item == "summary":
        job, facts = lambda: explain.explain_day(status), explain.summary_facts(status)
    else:
        problem = next(p for p in status["problems"] if p["id"] == item)
        job, facts = lambda: explain.explain_problem(problem), explain.problem_facts(problem)
    key = fingerprint(facts)
    answer = answers.get(key) or job()
    if answer["ai"]:
        answers[key] = answer
    return answer


def get_explanation(version, item):
    """Says stale if the records changed since the page asked."""
    with ai_lock:
        status = current_status()
        return answer_for(status, item) if status["version"] == version else {"stale": True}


def prepare_answers():
    """Asks the AI about every demo case at the start, so the demo does not wait for it."""
    for scenario in SCENARIOS:
        status = check(read_json(EXPECTED), generate(scenario))
        for item in [p["id"] for p in status["problems"]] + ["summary"]:
            with ai_lock:
                answer = answer_for(status, item)
            if not answer["ai"]:
                print(f"AI answers are not ready: {answer['note']}", flush=True)
                return
            time.sleep(0.1)  # lets a waiting page go first
    print("AI answers are ready for every demo case.", flush=True)


def new_run(data=None):
    global run_number
    with lock:
        run_number += 1
        if data:
            save(data)
        return run_number


def start_push(scenario):
    mine = new_run()
    started = threading.Event()

    def start(data):
        with lock:
            if mine == run_number:
                save(data)
        started.set()

    def update(change):
        with lock:
            if mine != run_number:
                return False
            data = read_json(RECORDS)
            change(data)
            save(data)
            return True

    threading.Thread(target=push_all, args=(scenario, start, update), daemon=True).start()
    started.wait(10)


def remove_file(name):
    with lock:
        data = read_json(RECORDS)
        data["records"] = [r for r in data["records"] if r["file"] != name]
        save(data)


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, kind="application/json", code=200):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/":
            self.reply((HERE / "page.html").read_bytes(), "text/html")
        elif url.path == "/api/status":
            self.reply(current_status())
        elif url.path == "/api/explain":
            query = parse_qs(url.query)
            try:
                self.reply(get_explanation(query["version"][0], query["item"][0]))
            except (KeyError, StopIteration):
                self.reply({"error": "unknown item"}, code=404)
        else:
            self.reply({"error": "not found"}, code=404)

    def do_POST(self):
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            if self.path == "/api/scenario":
                new_run(generate(body["name"]))
            elif self.path == "/api/push":
                generate(body["name"])  # refuses an unknown name before anything starts
                start_push(body["name"])
            elif self.path == "/api/remove":
                remove_file(body["file"])
            else:
                return self.reply({"error": "not found"}, code=404)
        except (ValueError, KeyError, TypeError) as error:
            return self.reply({"error": str(error)}, code=400)
        self.reply(current_status())

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    port = explain.SETTINGS["port"]
    save(generate("normal"))
    print(f"File Transfer Checker: http://localhost:{port}  (Ctrl+C to stop)")
    print(f"AI model: {explain.SETTINGS['model_name']} at {explain.SETTINGS['model_url']}")
    print("Preparing AI answers for the demo cases. This can take some minutes.", flush=True)
    threading.Thread(target=prepare_answers, daemon=True).start()
    try:
        ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
    except KeyboardInterrupt:
        pass
