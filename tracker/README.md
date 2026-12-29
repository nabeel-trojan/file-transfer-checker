# File transfer monitor

Finds late, missing and failed files across three stages (fetch, process, push) and explains each one with a local Ollama model. This version uses fake S3 and Elastic data.

## Run it

Needs Python 3.10 or newer. With fake data there is nothing to `pip install`.

1. `ollama pull gpt-oss:20b`
2. `python run.py`
3. Open `output/status.html`

Useful extras:

- `python run.py --now 10:00` checks the same day at another time.
- `python run.py --no-ai` skips Ollama.
- `python learn_patterns.py` suggests rules from past arrivals. Run `run.py` first.
- `python -m unittest -v` runs the tests.

If Ollama is off, the page still works and labels its text "Standard explanation".

## Files

| File | Purpose |
|---|---|
| `config.json` | Expected files, times, limits and the model name |
| `fake_data.py` | Creates the fake S3 list and logs |
| `checker.py` | The rules |
| `explain.py` | Ollama explanations and the standard texts |
| `learn_patterns.py` | Suggests rules from history |
| `live.py` | Live monitoring and alerts |
| `check_ollama.py` | Tests the link to Ollama |
| `two-pc/` | Setup scripts for Ollama on another PC |
| `sources.py` | Read-only S3 and Elastic readers |
| `page.py` | Builds the status page |

## Status rules

| Status | Meaning |
|---|---|
| Missing | Not in S3 after its due time plus the allowed delay |
| Failed | A login, connection, processing or push problem, or a file that is too small or incomplete |
| Late | Arrived, but a stage took longer than allowed |
| Waiting | Not finished, but still within its time |
| Unknown | S3 or fresh logs are not available |

A failed try followed by a successful retry is not reported as a problem.

## Live monitoring

- `python live.py --demo` plays a whole fake day quickly. Open `output/demo/status.html`.
- `python live.py` checks every 5 minutes. Open `output/status.html`; it refreshes itself.
- `python live.py --once` does one check, for Windows Task Scheduler.

One alert is sent when a problem starts or changes, and one when it is solved. Alerts go to the window, the page and `output/alerts.log`. To send them to a chat tool, set `webhook_url` in `config.json`. It sends `{"text": "..."}`, so check that your tool accepts that format.

To run it when nobody is signed in, create a Task Scheduler task that repeats every 5 minutes, with "Run whether user is logged on or not", program `python`, arguments `live.py --once` and "Start in" set to this folder. Set `OLLAMA_MODELS` and Ollama itself to run for that account too.

## Connect real data

1. `pip install boto3`
2. In `config.json`, fill in `s3` and `elastic`. Under `fields`, `stage_values` and `event_values`, put the names your logs really use.
3. Replace the sample `files` list with your own expected files.
4. Give the monitor read-only access: `s3:ListBucket` on the bucket, and an Elastic API key with only the `read` privilege on the log index.
5. Provide the keys as environment variables or an AWS profile, never in `config.json`. Elastic uses `ELASTIC_API_KEY`.
6. Set `data_source` to `real`, then run `python live.py --once`.

The log index should receive at least one entry every 30 minutes. Otherwise the monitor reports the logs as out of date (`log_max_age_min`).

Limits: due times must fall within one calendar day, each file is expected once a day, and "success" at push means our job finished, not that the destination processed the file.

## Docker dev setup

Runs everything locally: S3 (SeaweedFS), Elastic, a sample data sender, the live monitor and the page. It needs Docker Desktop and about 4 GB of memory for Docker. Start Ollama on Windows first.

| Task | Command |
|---|---|
| Start | `docker compose up -d --build` |
| Watch the sample files | `docker compose logs -f feeder` |
| Watch the monitor | `docker compose logs -f monitor` |
| Play the test day again | `docker compose up -d --force-recreate feeder monitor` |
| Add Kibana | `docker compose --profile kibana up -d` |
| Stop | `docker compose down` |
| Stop and delete the dev data | `docker compose down -v` |

- Status page: http://localhost:8080
- Elastic: http://localhost:9200, index `file-transfer-logs`
- Kibana, if started: http://localhost:5601
- S3: http://localhost:8333, bucket `file-transfer`

The test day takes about 10 minutes. The feeder empties the dev bucket and index each time it starts, and it refuses any address that is not local. Never put real keys in `.env`.

To run Ollama in Docker too, change `OLLAMA_URL` in `.env` as described there, then run `docker compose --profile ollama up -d` and `docker compose exec ollama ollama pull gpt-oss:20b`.

## Ollama on another PC

Ollama runs on the GPU PC and Docker runs on this one. Both must be on the same network. Only the short facts about each problem go to the GPU PC.

1. **Docker PC:** find its address with `(Get-NetIPConfiguration | Where-Object IPv4DefaultGateway).IPv4Address.IPAddress`.
2. **GPU PC:** copy `two-pc\1-ollama-pc.ps1` there. Open PowerShell as administrator in that folder and run
   `powershell -ExecutionPolicy Bypass -File 1-ollama-pc.ps1 -DockerPcIp <Docker PC address>`.
   It makes Ollama listen on the network and opens port 11434 for the Docker PC only. It also turns off other inbound firewall rules for ollama.exe.
3. **Docker PC:** in the project folder run
   `powershell -ExecutionPolicy Bypass -File two-pc\2-docker-pc.ps1 -OllamaPcIp <GPU PC address>`.
4. **Docker PC:** `docker compose up -d --build`, then `docker compose exec monitor python check_ollama.py`.

Good to know:

- Router addresses can change. Reserve a fixed address for both PCs in the router, or run both scripts again after a change.
- Turn off sleep on the GPU PC. While it is off, monitoring continues with standard explanations.
- Ollama has no login and the traffic is not encrypted, so use a trusted network and never forward port 11434 on the router.
- If the GPU PC runs Linux: `sudo systemctl edit ollama.service`, add `[Service]` and `Environment="OLLAMA_HOST=0.0.0.0:11434"`, then `sudo systemctl restart ollama`. Allow the Docker PC only, for example `sudo ufw allow from <Docker PC address> to any port 11434 proto tcp`.
- To undo on the GPU PC (administrator): `[Environment]::SetEnvironmentVariable("OLLAMA_HOST", $null, "Machine")` and `Remove-NetFirewallRule -DisplayName "Ollama for file-transfer-monitor"`, then restart Ollama. Rules the script turned off stay off.
