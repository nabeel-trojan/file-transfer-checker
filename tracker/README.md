# File transfer tracker

Follows each file through three services (pull, process, deliver) by its UUID, using the events they already save in Elastic. It learns what is normal for each file, finds late, missing, failed and stuck files, and explains each problem with a local AI model. Everything runs without internet.

Based on a teammate's File Transfer monitor. The older version of this project is still in the folder above.

## Run the demo

Needs Docker, Ollama with `qwen3.5:9b`, and Python 3.9 or newer. There is nothing to `pip install`. Run from the project folder:

1. `docker compose up -d`
2. `python3 demo/demo.py`
3. Open http://localhost:8080

Start it at least 5 minutes before you present, so the AI texts for the demo cases are ready. They are kept for the rest of the day. Until a text is ready, or if Ollama is off, the page shows a standard explanation and says so.

| Button | What it shows |
|---|---|
| Normal day | No false alarms, although one delivery needed a second try |
| Easy | The bank statement never arrives |
| Medium | One late file and one empty file, as two different problems |
| Hard | All 5 Warehouse files fail with one common cause |
| Stuck | The processor stops, and files from several sources wait at the same step |
| Play the day live | Sends the chosen day to Elastic event by event, 05:00 to 12:00 in about 70 seconds |
| Remove this file | Deletes the events of any file you pick, so it becomes missing |

The demo uses a fake clock that stops at 12:00. To stop: Ctrl+C, then `docker compose stop`.

## How it works

1. The services send events, and the events handler saves them in Elastic. In the demo, `demo/demo.py` plays both parts.
2. `learn_patterns.py` reads 42 days of events and works out the days, arrival time, size and time per stage for each file type. It uses plain statistics, not AI.
3. `checker.py` compares today's events with those limits. It decides every status.
4. `explain.py` asks the AI for the likely reason, the next step and a summary of the day. The AI cannot change a status.

Files with less than 12 good days of history are marked "still learning" and are not reported as missing or late.

## Rules

| Status | Meaning |
|---|---|
| Missing | No event after the learned time plus 10 minutes, or the source did not have the file |
| Failed | A login, connection, processing or delivery error, an empty or very small file, or a file stuck at one step |
| Late | Arrived or finished later than the learned limit |
| Waiting | Still has time |
| Unknown | Elastic cannot be read, or no events are coming in at all |

Three or more files with the same fault are shown as one problem.

## Use it with the real Elastic

1. In `config.json`, set `elastic.url` and `elastic.index`. Under `fields`, `stage_values` and `event_values`, put the names your events really use.
2. List the owner of each source under `owners`.
3. Give it an API key with only the `read` privilege, in the variable `ELASTIC_API_KEY`. Never put it in a file.
4. Run `python3 server.py`, not the demo script. It uses the real clock and never writes to Elastic.

To correct a learned limit, add it under `overrides`, for example `"STMT_{date}.txt": {"alert_after": "09:00"}`.

Limits: month-end files and holidays must be handled by a person, one file must finish within one calendar day, and an input file that is split into several output files is not supported yet.

## Test

`python3 -m unittest -v` in this folder. It needs no Elastic and no AI.
