"""Runs every demo case through one or more models, to compare answers and speed.
Usage: python try_model.py [model name] [model name ...]"""
import json
import sys
import time

from checker import check
from explain import SETTINGS, explain_day, explain_problem
from generate_records import EXPECTED, SCENARIOS, generate

expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
for model in sys.argv[1:] or [SETTINGS["model_name"]]:
    settings = {**SETTINGS, "model_name": model}
    print(f"\n##### {model}")
    for scenario in SCENARIOS:
        status = check(expected, generate(scenario))
        jobs = [(p["id"], explain_problem, p) for p in status["problems"]] + [("Summary", explain_day, status)]
        for name, function, subject in jobs:
            start = time.monotonic()
            answer = function(subject, settings)
            label = "AI" if answer.pop("ai") else "FIXED TEXT, " + answer["note"]
            answer.pop("note")
            print(f"\n[{scenario}] {name}  ({time.monotonic() - start:.0f} s, {label})")
            for text in answer.values():
                print("  " + text)
