# File transfer tracker, Quarkus version

The same tracker as `../tracker` and `../demo`, in Java 21 and Quarkus 3.33 LTS. It reads events from Elastic, learns what is normal, finds late, missing, failed and stuck files, and explains them with a local AI model. The rules are described in `../tracker/README.md`.

## Run the demo

Needs Docker (Colima), Ollama with `qwen3.5:9b`, Java 21 and Maven. From the project folder:

    ./quarkus/start-demo.sh

Then open http://localhost:8090. Start it at least 10 minutes before you present, so the AI texts are ready. They are saved and reused for the rest of the day. Stop it with Ctrl+C.

It uses its own port and Elastic index, so it can run next to the Python demo on port 8080.

## Where things are

| Place | What it does |
|---|---|
| `tracker/PatternLearner` | Learns the limits from 42 days of events |
| `tracker/Checker` | The rules: status, stage, cause and grouping |
| `tracker/ElasticEvents` | Reads Elastic. Never writes |
| `tracker/Explainer` | Asks Ollama, with standard texts as fallback |
| `tracker/Monitor` | Checks every minute, sends alerts, keeps AI texts |
| `tracker/Page`, `index.html` | The simple page |
| `chat/`, `chat.html` | Trakkii Chat Agent: general questions to Ollama. It cannot see the tracker's data |
| `demo/` | Fake events and the demo buttons. The tracker never uses it, and a test checks that |

For a React page, use `GET /api/report`: files, problems, texts and learned limits as JSON.

## Use it with the real Elastic

Set the address, index and field names in `application.properties`, put a read-only API key in `ELASTIC_API_KEY`, and run it without the demo:

    java -jar target/quarkus-app/quarkus-run.jar

The demo is off by default. When it is on, it replaces its index at each start, so it refuses any Elastic that is not on this computer.

## Test

`mvn test`. `ParityTest` compares Java with answers saved from the Python version. `python3 compare/export_python.py` makes those answers again. `ElasticEventsTest` is skipped if Elastic is not running.
