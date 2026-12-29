"""Live-mode tests. Run all tests: python -m unittest"""
import contextlib, copy, io, json, os, tempfile, threading, unittest
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock
import live, sources
from fake_data import DEMO, make_day

CFG = json.loads(Path("config.json").read_text(encoding="utf-8"))
CFG["data_source"], CFG["live"]["webhook_url"] = "fake", ""
DAY = date(2026, 12, 29)
T0 = datetime(2026, 12, 29, tzinfo=timezone(timedelta(hours=4)))


def server(case, handler):
    """handler(method, path, body) -> (code, reply)"""
    class H(BaseHTTPRequestHandler):
        def go(self):
            b = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            code, out = handler(self.command, self.path, json.loads(b) if b else None)
            self.send_response(code); self.end_headers(); self.wfile.write(json.dumps(out).encode())
        do_POST = do_DELETE = go
        def log_message(self, *a): pass
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    case.addCleanup(s.server_close); case.addCleanup(s.shutdown)
    return f"http://127.0.0.1:{s.server_port}"


class Live(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.dir = Path(t.name)

    def check(self, hhmm, cfg=CFG, ai=False):
        h, m = map(int, hhmm.split(":"))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return live.check(cfg, DAY, T0 + timedelta(hours=h, minutes=m), ai, self.dir, "", 300)

    def alerts(self):
        p = self.dir / "alerts.log"
        return p.read_text(encoding="utf-8").splitlines() if p.exists() else []

    def test_whole_day_alerts_once_per_problem(self):
        for m in range(5 * 60, 15 * 60, 5):
            self.check(f"{m // 60}:{m % 60}")
        got = self.alerts()
        self.assertEqual(len(got), len({a[17:] for a in got}), "an alert was repeated")
        fx = [a.split()[2] for a in got if "FXRATES" in a]
        self.assertEqual(fx, ["MISSING:", "LATE:"])
        self.assertEqual([a.split()[2] for a in got if "PAYADJ" in a], ["FAILED:", "SOLVED:"])

    def test_undelivered_alert_is_retried(self):
        up, got = [False], []
        def hook(m, p, b):
            if up[0]: got.append(b["text"])
            return (200 if up[0] else 500), {}
        cfg = copy.deepcopy(CFG); cfg["live"]["webhook_url"] = server(self, hook) + "/hook"
        self.check("06:20", cfg); self.assertEqual(self.alerts(), [])
        up[0] = True
        self.check("06:25", cfg); self.check("06:30", cfg)
        self.assertEqual(sum("PAY_2026" in g for g in got), 1)

    def test_ollama_called_only_for_changes(self):
        calls = []
        def ai(m, p, b):
            calls.append(b); return 200, {"message": {"content": '{"reason":"r","next_step":"n","summary":"s"}'}}
        cfg = copy.deepcopy(CFG); cfg["ollama"]["url"] = server(self, ai)
        self.check("12:00", cfg, True); n = len(calls)
        self.assertEqual(n, 7)  # six problems and one summary
        rep = self.check("12:05", cfg, True)
        self.assertEqual(len(calls), n); self.assertEqual(rep["summary"], "s")

    def test_outage_is_one_alert_and_no_false_solved(self):
        self.check("12:00"); before = len(self.alerts())
        with mock.patch.object(live, "read_all", return_value=(None, None, ["S3: down"])):
            self.check("12:05"); self.check("12:10")
        self.check("12:15")
        new = self.alerts()[before:]
        self.assertEqual([a.split()[2] for a in new], ["MONITORING", "SOLVED:"])


class RealReaders(unittest.TestCase):
    def test_elastic_pages_and_field_names(self):
        docs = [{"@timestamp": (T0 + timedelta(seconds=i)).isoformat(), "app": {"step": "UPLOAD", "result": "OK"},
                 "path": f"/out/F{i}.csv", "size": "12"} for i in range(5003)]
        seen = []
        def es(m, p, b):
            seen.append((m, p))
            if p.startswith("/logs/_pit"): return 200, {"id": "x"}
            if m == "DELETE": return 200, {}
            s = b.get("search_after", [-1])[0] + 1
            return 200, {"pit_id": "x", "hits": {"hits": [{"_source": d, "sort": [i]} for i, d in list(enumerate(docs))[s:s + b["size"]]]}}
        cfg = copy.deepcopy(CFG)
        cfg["elastic"].update(url=server(self, es), index="logs", stage_values={"push": "UPLOAD"}, event_values={"success": "OK"},
                              fields={"time": "@timestamp", "stage": "app.step", "event": "app.result", "file": "path", "message": "msg", "bytes": "size"})
        out = sources.read_elastic(cfg, DAY)
        self.assertEqual(len(out), 5003)
        self.assertEqual({k: out[-1][k] for k in ("stage", "event", "file", "bytes")}, {"stage": "push", "event": "success", "file": "F5002.csv", "bytes": 12})
        self.assertEqual(seen[-1], ("DELETE", "/_pit"))

    def test_s3_with_simulator(self):
        try:
            import boto3
            from moto import mock_aws
        except ImportError:
            self.skipTest("boto3 and moto are not installed")
        with mock.patch.dict(os.environ, {"AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test"}), mock_aws():
            c = boto3.client("s3", region_name="us-east-1"); c.create_bucket(Bucket="test-bucket")
            for i in range(1005): c.put_object(Bucket="test-bucket", Key=f"in/x/A{i}.csv", Body=b"abc")
            cfg = copy.deepcopy(CFG); cfg["s3"].update(bucket="test-bucket", region="us-east-1", inbound_prefix="in/", outbound_prefix="out/")
            out = sources.read_s3(cfg, datetime.now(timezone.utc).date())
        self.assertEqual(len(out), 1005); self.assertEqual((out[0]["key"], out[0]["size"]), ("inbound/A0.csv", 3))

    def test_unreadable_source_is_none(self):
        cfg = copy.deepcopy(CFG); cfg["data_source"] = "real"; cfg["elastic"]["url"] = "http://127.0.0.1:9"
        with mock.patch.object(sources, "read_s3", side_effect=OSError("denied")):
            s3, logs, err = sources.read_all(cfg, DAY)
        self.assertEqual((s3, logs, len(err)), (None, None, 2))


if __name__ == "__main__":
    unittest.main()
