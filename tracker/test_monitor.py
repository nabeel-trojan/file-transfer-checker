"""Run: python -m unittest -v"""
import json, random, threading, unittest
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from checker import PROBLEMS, check_day
from explain import STANDARD, explain
from fake_data import DEMO, TRUTH, make_day, make_history
from learn_patterns import learn, to_pattern
from page import render

CFG = json.loads(Path("config.json").read_text(encoding="utf-8"))
DAY = date(2026, 12, 29)
TZ = timezone(timedelta(hours=4))
at = lambda s: datetime.combine(DAY, datetime.strptime(s, "%H:%M").time(), TZ)


def run(sc, now="23:30", fid="stock"):
    all_sc = {f["id"]: "ok" for f in CFG["files"]} | {fid: sc}
    rep = check_day(CFG, DAY, at(now), *make_day(CFG, DAY, all_sc))
    return next(f for f in rep["files"] if f["id"] == fid)


class Rules(unittest.TestCase):
    def test_random_days_match_the_truth(self):
        n = 0
        for seed in range(300):
            rnd = random.Random(seed)
            sc = {f["id"]: rnd.choice(list(TRUTH)) for f in CFG["files"]}
            for f in check_day(CFG, DAY, at("23:30"), *make_day(CFG, DAY, sc, seed))["files"]:
                self.assertEqual((f["status"], f["stage"], f["cause"]), TRUTH[sc[f["id"]]], (seed, f["id"], sc[f["id"]]))
                n += 1
        self.assertEqual(n, 3000)

    def test_deadline_edge(self):  # stock: due 07:30 + 15 min
        self.assertEqual(run("no_log", "07:45")["status"], "waiting")
        self.assertEqual(run("no_log", "07:46")["status"], "missing")

    def test_old_logs_mean_unknown_not_missing(self):
        s3, logs = make_day(CFG, DAY, {f["id"]: "no_log" for f in CFG["files"]})
        logs = [l for l in logs if datetime.fromisoformat(l["@timestamp"]) < at("06:00")]
        self.assertEqual({f["status"] for f in check_day(CFG, DAY, at("20:00"), s3, logs)["files"]}, {"unknown"})

    def test_s3_down_means_unknown(self):
        self.assertEqual({f["status"] for f in check_day(CFG, DAY, at("20:00"), None, [])["files"]}, {"unknown"})

    def test_every_cause_has_a_standard_text(self):
        self.assertTrue({c for _, _, c in TRUTH.values() if c} <= set(STANDARD))


class Patterns(unittest.TestCase):
    def test_names(self):
        self.assertEqual(to_pattern("PAY_20261229_01.csv"), "PAY_{date}_{seq}.csv")
        self.assertEqual(to_pattern("X-2026-12-29.txt"), "X-{date-}.txt")

    def test_learns_configured_times(self):
        rules = {r["input"]: r for r in learn(make_history(CFG, DAY), 4)}
        for f in CFG["files"]:
            h, m = map(int, f["due"].split(":")); lh, lm = map(int, rules[f["input"]]["due"].split(":"))
            self.assertLessEqual(abs(h * 60 + m - lh * 60 - lm), 10, f["id"])
            self.assertEqual(rules[f["input"]]["days"], f["days"])

    def test_rare_files_are_not_trusted(self):
        self.assertIn("by hand", learn([{"key": "inbound/M_20261201.csv", "size": 9, "last_modified": "2026-12-01T05:00:00+00:00"}], 4)[0]["confidence"])


class AI(unittest.TestCase):
    def report(self):
        return check_day(CFG, DAY, at("12:00"), *make_day(CFG, DAY, DEMO))

    def serve(self, answer):
        seen = []
        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                b = json.dumps({"message": {"content": answer}}).encode()
                self.send_response(200); self.end_headers(); self.wfile.write(b)
            def log_message(self, *a): pass
        s = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        return CFG | {"ollama": CFG["ollama"] | {"url": f"http://127.0.0.1:{s.server_port}"}}, seen

    def test_ai_text_is_used_but_status_is_not_changed(self):
        cfg, seen = self.serve('{"reason":"R <script>","next_step":"N","summary":"S","status":"on_time"}')
        rep = self.report(); before = [f["status"] for f in rep["files"]]
        explain(cfg, rep, PROBLEMS)
        self.assertEqual(before, [f["status"] for f in rep["files"]])
        self.assertEqual((rep["summary"], rep["summary_by"]), ("S", "gpt-oss:20b"))
        self.assertEqual(seen[0]["model"], "gpt-oss:20b")
        self.assertNotIn("<script>", render(rep))

    def test_bad_answer_falls_back(self):
        cfg, _ = self.serve("sorry, no JSON")
        rep = explain(cfg, self.report(), PROBLEMS)
        self.assertTrue(all(f["explained_by"] == "standard" for f in rep["files"] if f["cause"]))

    def test_ollama_off_falls_back(self):
        cfg = CFG | {"ollama": CFG["ollama"] | {"url": "http://127.0.0.1:9"}}
        rep = explain(cfg, self.report(), PROBLEMS)
        self.assertTrue(rep["ai_error"]); self.assertIn("missing", rep["summary"])


if __name__ == "__main__":
    unittest.main()
