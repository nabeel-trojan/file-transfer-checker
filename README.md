# File Transfer Checker

> On this branch the new version is in [tracker/](tracker/README.md), with Elastic and learned patterns. The files in this folder are the earlier version, which is also on `develop`.

Compares expected files with the files that arrived. Marks late, missing, failed and unusual files,
raises them on a status page, and uses a local AI model to explain the likely reason and what to check first.
All data is fake. Nothing leaves the machine.

## Start

Needs Python 3.9 or newer, and no other Python packages. On a Mac, type `python3` instead of `python`.

    python server.py

Open http://localhost:8000. Without the AI model the page still works, but shows fixed text and says
"Fixed text, not AI". The task asks for AI, so set up the model before the demo.

## Set up the AI model without internet

On a machine with internet:

1. Download the Ollama installer (version 0.31.2 or newer) from https://ollama.com/download
2. Install it there and run `ollama pull qwen3.5:9b` (about 6.6 GB).
3. Take the installer, the Python installer, this folder, and the Ollama models folder.
   On Windows the models folder is `C:\Users\<you>\.ollama\models`, on Mac `~/.ollama/models`.

On the demo machine, after the office has checked the files:

1. Install Ollama and Python.
2. Copy the models folder to the same place under your own user, then restart Ollama.
3. Run `ollama list`. It should show `qwen3.5:9b`.
4. Run `python try_model.py`. It prints every AI answer and the seconds it took.

To compare models: `python try_model.py qwen3.5:9b gpt-oss:20b`

## Settings (`settings.json`)

| Setting | Meaning |
|---|---|
| `model_url` | Address of the AI server. Ollama on this machine, or a shared office server with an OpenAI-style address |
| `model_name` | Any model that server has |
| `reasoning_effort` | `none` turns off long thinking, which is much faster on a laptop. Empty text leaves it out |
| `time_limit_seconds` | After this, the page shows fixed text |
| `port` | Port of the status page |

## Demo script

Start `server.py` early and wait until it prints "AI answers are ready for every demo case". The answers
then appear at once. This took about 4 minutes on a 4-core machine with 16 GB and no graphics card. Do not restart it before the demo, because it would prepare them again.

1. **Normal day.** Six sources, no problems. One HR file is due at 18:00, so it is waiting, not missing.
2. **Play the file push.** Files copy from `data/push/outbox` to `data/push/arrived`, and the page fills in
   as they arrive. This works for every case.
3. **Easy.** One payroll file is missing, with what to check first. You can also press Remove next to any
   file. The AI has not prepared those answers, so it needs some seconds.
4. **Medium.** The bank statement is 47 minutes late and the stock file has 0 bytes: two different problems.
5. **Hard.** All five Warehouse files fail with the same login error: one group, one common cause.
6. **Unusual.** The web shop orders come in time but at a tenth of their usual size. The schedule alone
   would miss this.

## How it works

| File | Job |
|---|---|
| `expected_files.json` | Expected files, due times, extra minutes allowed, next job |
| `generate_records.py` | Creates the fake records and 30 past days in `data/records.json` |
| `push_demo.py` | Copies fake files between two folders and records each copy |
| `checker.py` | The rules. Plain code decides every status |
| `explain.py` | Asks the local AI model for the explanations and summary, and holds the fixed text |
| `server.py`, `page.html` | The status page |
| `try_model.py` | Runs every case through one or more models |
| `test_checker.py` | Tests: `python test_checker.py` |

- The demo clock ends at 10:30, so results are the same whenever you present.
- Three or more files from one source with the same problem become one group.
- A file is unusual when its size or time is more than three usual spreads from the median of its past days.
- The rejected login in the hard case is simulated.
- All due times must be on the same day; a schedule that crosses midnight is not supported.
- The tool never reads what is inside a file and never sends one again.
