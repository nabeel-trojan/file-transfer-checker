"""Run in this folder: python3 -m unittest -v     (needs no Elastic and no AI)"""
import copy, json, random, sys, threading, unittest
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "demo"))
import demo_events as fake
import explain, sources
from checker import check_day
from learn_patterns import file_type, learn
from page import render_day, render_learned
from server import Monitor, load_config

CFG = load_config()
DAY = date(2026, 12, 29)
TZ = timezone(timedelta(hours=4))
at = lambda s, day=DAY: datetime.combine(day, datetime.strptime(s, "%H:%M").time(), TZ)
read = lambda events: [sources.event(CFG["elastic"], e) for e in events]
RULES = learn(read(fake.make_history(DAY)), 4)
NAMES = {f.id: f.name for f in fake.FILES}


def day(faults=None, now="23:00", seed=0, **k):
    return check_day(CFG, RULES, DAY, at(now), read(fake.make_day(DAY, faults, seed=seed, **k)))


def case(name, now="12:00"):
    return check_day(CFG, RULES, DAY, at(now), read(fake.make_case(name, DAY)))


def one(rep, fid):
    return next(f for f in rep["files"] if file_type(f["file"]) == NAMES[fid])


class Learning(unittest.TestCase):
    def test_learns_the_real_behaviour_on_many_histories(self):
        for seed in range(20):
            got = {r["type"]: r for r in learn(read(fake.make_history(DAY, seed=seed)), 4)}
            for f in fake.FILES:
                if f.id == "loyalty":  # six days are too few to be accurate, which is why it is not trusted yet
                    continue
                r = got[f.name]
                mins = lambda s: int(s[:2]) * 60 + int(s[3:])
                self.assertLessEqual(abs(mins(r["usual_arrival"]) - mins(f.arrives)), 4, (seed, f.id))
                self.assertLessEqual(mins(r["expected_by"]) - mins(f.arrives), f.spread * 1.2 + 2, (seed, f.id))
                self.assertLess(abs(r["usual_kb"] / f.kb - 1), .1, (seed, f.id))
                self.assertLessEqual(abs(r["process_usual_min"] - f.process), 1, (seed, f.id))
                self.assertEqual((r["days"], r["date_shift"], r["ready"]), (list(f.days), f.shift, True), (seed, f.id))
            self.assertFalse(got["LOYALTY_{date}.csv"]["ready"])

    def test_file_types(self):
        self.assertEqual(file_type("PAY_20261229_01.csv"), "PAY_{date}_01.csv")
        self.assertEqual(file_type("X-2026-12-29-004182.txt"), "X-{date-}-{seq}.txt")

    def test_a_person_can_correct_a_limit(self):
        r = next(r for r in learn(read(fake.make_history(DAY)), 4, {"STMT_{date}.txt": {"alert_after": "09:00"}}) if r["source"] == "Bank" and r["corrected"])
        self.assertEqual(r["alert_after"], "09:00")


class Rules(unittest.TestCase):
    def test_every_fault_is_found(self):
        n = 0
        for seed in range(200):
            rnd = random.Random(seed)
            for f in fake.FILES:
                if f.id == "loyalty":
                    continue
                fault = rnd.choice(list(fake.TRUTH))
                got = one(day({f.id: fault}, seed=seed), f.id)
                self.assertEqual((got["status"], got["stage"], got["cause"]), fake.TRUTH[fault], (seed, f.id, fault, got))
                n += 1
        self.assertEqual(n, 3000)

    def test_normal_days_raise_few_false_alarms(self):
        wrong = [f for seed in range(200) for f in day(seed=seed)["files"] if f["status"] != "on_time"]
        self.assertLessEqual(len(wrong), 3, wrong[:3])

    def test_waiting_until_the_learned_limit(self):
        limit = next(r for r in RULES if r["type"] == NAMES["bank_stmt"])["alert_after"]
        after = (at(limit) + timedelta(minutes=1)).strftime("%H:%M")
        self.assertEqual(one(day({"bank_stmt": "missing"}, limit), "bank_stmt")["status"], "waiting")
        self.assertEqual(one(day({"bank_stmt": "missing"}, after), "bank_stmt")["status"], "missing")

    def test_new_file_type_is_not_reported_missing(self):
        self.assertFalse([f for f in day({"loyalty": "missing"})["files"] if "LOYALTY" in f["file"]])

    def test_no_events_means_unknown(self):
        self.assertEqual({f["status"] for f in check_day(CFG, RULES, DAY, at("20:00"), [])["files"]}, {"unknown"})
        rep = check_day(CFG, RULES, DAY, at("20:00"), None)
        self.assertEqual({f["cause"] for f in rep["files"]}, {"elastic_unreadable"})
        self.assertEqual(len(rep["problems"]), 1)


class Cases(unittest.TestCase):
    def shape(self, name):
        return [(p["status"], p["stage"], p["cause"], len(p["files"]), p["scope"]) for p in case(name)["problems"]]

    def test_cases(self):
        self.assertEqual(self.shape("normal"), [])
        self.assertEqual(self.shape("easy"), [("missing", "pull", "never_arrived", 1, "file")])
        self.assertEqual(self.shape("medium"), [("failed", "pull", "empty", 1, "file"), ("late", "pull", "arrived_late", 1, "file")])
        self.assertEqual(self.shape("hard"), [("failed", "pull", "login", 5, "source")])
        stuck = self.shape("stuck")
        self.assertEqual([(x[2], x[4]) for x in stuck], [("processor_down", "service")])
        self.assertGreaterEqual(stuck[0][3], 6)

    def test_file_is_followed_by_uuid_when_its_name_changes(self):
        f = one(case("normal"), "payroll")
        self.assertEqual((f["status"], f["delivered_as"]), ("on_time", "PAYROLL_20261229.xml"))

    def test_whole_day_alerts_once_per_problem(self):
        now = [at("05:00")]
        for name, expected in (("normal", 0), ("easy", 1), ("medium", 3)):  # the late file is first missing, then late
            m = Monitor(CFG, clock=lambda: now[0])
            for i in range(0, 421, 6):
                now[0] = at("05:00") + timedelta(minutes=i)
                m.alert(case(name, f"{now[0]:%H:%M}"))
            self.assertEqual(len(m.alerts), expected, m.alerts)


class AI(unittest.TestCase):
    def serve(self, answer):
        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                b = json.dumps({"message": {"content": answer}}).encode()
                self.send_response(200); self.end_headers(); self.wfile.write(b)
            def log_message(self, *a): pass
        s = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        cfg = copy.deepcopy(CFG); cfg["ollama"]["url"] = f"http://127.0.0.1:{s.server_port}"
        return cfg

    def test_ai_text_is_used_escaped_and_cannot_change_a_status(self):
        cfg, rep, cache = self.serve('{"reason":"R <script>","next_step":"N","summary":"S","status":"on_time"}'), case("medium"), {}
        before = [f["status"] for f in rep["files"]]
        for _, prompt, fields in explain.tasks(rep):
            cache[explain.cache_key(cfg, prompt)] = explain.ask(cfg, prompt, fields)
        explain.add_texts(cfg, rep, cache)
        self.assertEqual(before, [f["status"] for f in rep["files"]])
        self.assertEqual((rep["summary"], rep["problems"][0]["next_step"]), ("S", "N"))
        self.assertNotIn("<script>", render_day(rep, [], False, None))

    def test_bad_answer_is_refused(self):
        with self.assertRaises(ValueError):
            explain.ask(self.serve("sorry, no JSON"), "x", ("reason",))

    def test_standard_text_exists_for_every_fault(self):
        for fault in fake.TRUTH:
            rep = explain.add_texts(CFG, day({"stock": fault}), {})
            self.assertTrue(all(p["reason"] and p["next_step"] for p in rep["problems"]))
            self.assertIn("On time", render_day(rep, [], False, "off"))
        self.assertIn("Still learning", render_learned(RULES, 42))


if __name__ == "__main__":
    unittest.main()
