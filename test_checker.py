import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from checker import check
from explain import explain_day, explain_problem, read_answer
from generate_records import EXPECTED, generate

DAY = "2026-01-15"
expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
run = lambda data: check(expected, data)


def one(time=None, now="10:00", history=(), **changes):
    """Check a single file due 09:00 with 10 minutes of grace."""
    plan = {"sources": [{"id": "s", "name": "S", "files": [
        {"name": "a_{date}", "due": "09:00", "grace_minutes": 10, "next_job": "J"}]}]}
    record = {"source": "s", "file": f"a_{DAY}", "time": f"{DAY}T{time}:00", "size_bytes": 5,
              "result": "ok", "error_code": None, "error_message": None, **changes}
    data = {"day": DAY, "check_time": f"{DAY}T{now}:00", "scenario": "x", "pushing": False,
            "records": [record] if time else [], "history": {"a_{date}": list(history)}}
    return check(plan, data)["sources"][0]["files"][0]


class Rules(unittest.TestCase):
    def test_edges_of_the_grace_time(self):
        self.assertEqual(one("09:10")["status"], "ok")
        self.assertEqual(one("09:11")["status"], "late")
        self.assertEqual(one(now="09:10")["status"], "waiting")
        self.assertEqual(one(now="09:11")["status"], "missing")

    def test_failed_and_empty(self):
        self.assertEqual(one("08:50", size_bytes=0)["reason"], "EMPTY_FILE")
        self.assertEqual(one("08:50", result="failed")["reason"], "UNKNOWN_ERROR")
        self.assertEqual(one("09:30", result="failed")["status"], "failed")

    def test_record_after_check_time_is_ignored(self):
        self.assertEqual(one("10:30")["status"], "missing")

    def test_latest_try_counts(self):
        data = generate("hard", DAY)
        for r in [r for r in data["records"] if r["file"].startswith("wh_orders")]:
            data["records"].append({**r, "time": f"{DAY}T08:12:00", "size_bytes": 9, "result": "ok"})
        self.assertEqual(run(data)["counts"]["failed"], 4)


class DemoCases(unittest.TestCase):
    def test_normal(self):
        s = run(generate("normal", DAY))
        self.assertEqual((s["problems"], s["unexpected"]), ([], []))
        self.assertGreaterEqual(len(s["sources"]), 5)

    def test_easy(self):
        self.assertEqual([p["status"] for p in run(generate("easy", DAY))["problems"]], ["missing"])

    def test_removing_any_file_makes_only_that_file_missing(self):
        full = generate("normal", DAY)
        for r in full["records"]:
            left = [x for x in full["records"] if x is not r]
            self.assertEqual([(p["status"], p["id"]) for p in run({**full, "records": left})["problems"]],
                             [("missing", r["file"])])

    def test_medium(self):
        self.assertEqual({(p["status"], p["reason"]) for p in run(generate("medium", DAY))["problems"]},
                         {("late", "ARRIVED_LATE"), ("failed", "EMPTY_FILE")})

    def test_hard(self):
        problems = run(generate("hard", DAY))["problems"]
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0]["grouped"])
        self.assertEqual(len(problems[0]["files"]), 5)

    def test_unusual(self):
        self.assertEqual([(p["status"], p["reason"]) for p in run(generate("unusual", DAY))["problems"]],
                         [("unusual", "UNUSUAL_SIZE")])


class Pattern(unittest.TestCase):
    past = [{"minutes_from_due": -5 - i % 3, "size_bytes": 1000 + i} for i in range(10)]

    def check(self, time, size, past=None):
        return one(time, size_bytes=size, history=self.past if past is None else past)

    def test_normal_file(self):
        self.assertEqual(self.check("08:54", 1010)["status"], "ok")

    def test_size_far_from_normal(self):
        self.assertEqual(self.check("08:54", 100)["reason"], "UNUSUAL_SIZE")
        self.assertEqual(self.check("08:54", 9000)["reason"], "UNUSUAL_SIZE")

    def test_small_differences_are_normal(self):
        self.assertEqual(self.check("08:46", 1190)["status"], "ok")

    def test_time_far_from_normal(self):
        self.assertEqual(self.check("08:20", 1000)["reason"], "UNUSUAL_TIME")

    def test_needs_ten_past_days(self):
        self.assertEqual(self.check("08:54", 100, self.past[:9])["status"], "ok")

    def test_late_and_empty_come_first(self):
        self.assertEqual(self.check("09:30", 100)["status"], "late")
        self.assertEqual(self.check("08:54", 0)["reason"], "EMPTY_FILE")


class StandInModel(BaseHTTPRequestHandler):
    """Plays the AI server. Each test sets the replies."""
    replies, asked, delay = [], [], 0

    def do_POST(self):
        self.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        time.sleep(self.delay)
        text = self.replies.pop(0)
        body = json.dumps({"choices": [{"message": {"content": text}}]}).encode()
        try:
            self.send_response(500 if text == "error" else 200)
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass  # the tool stopped waiting, which is what the slow test wants

    def log_message(self, *args):
        pass


class LocalAI(unittest.TestCase):
    good = json.dumps({"explanation": "Because.", "next_step": "Look."})

    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), StandInModel)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.settings = {"model_url": f"http://127.0.0.1:{self.server.server_port}/v1", "model_name": "m",
                         "reasoning_effort": "none", "time_limit_seconds": 5}
        StandInModel.asked, StandInModel.delay = [], 0
        self.status = run(generate("hard", DAY))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def explain(self, *replies):
        StandInModel.replies = list(replies)
        return explain_problem(self.status["problems"][0], self.settings)

    def test_good_answer(self):
        answer = self.explain(self.good)
        self.assertEqual((answer["ai"], answer["explanation"], answer["next_step"]), (True, "Because.", "Look."))

    def test_answer_with_extra_text(self):
        self.assertEqual(read_answer("<think>{x}</think>Sure:\n```json\n" + self.good + "\n```", ["next_step"]),
                         {"next_step": "Look."})

    def test_bad_answer_is_tried_once_more(self):
        self.assertTrue(self.explain("no json", self.good)["ai"])
        self.assertEqual(len(StandInModel.asked), 2)

    def test_two_bad_answers_give_fixed_text(self):
        answer = self.explain('{"explanation": ""}', "[1]")
        self.assertFalse(answer["ai"])
        self.assertIn("login was rejected", answer["explanation"])

    def test_server_error_gives_fixed_text(self):
        self.assertIn("500", self.explain("error")["note"])

    def test_slow_model_gives_fixed_text(self):
        StandInModel.delay, self.settings["time_limit_seconds"] = 1.5, 1
        self.assertIn("too long", self.explain(self.good)["note"])

    def test_model_not_running_gives_fixed_text(self):
        self.settings["model_url"] = "http://127.0.0.1:9/v1"
        answer = explain_day(self.status, self.settings)
        self.assertIn("not running", answer["note"])
        self.assertIn("5 failed", answer["summary"])


if __name__ == "__main__":
    unittest.main()
