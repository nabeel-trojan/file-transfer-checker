package filetracker.tracker;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.io.IOException;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.zip.GZIPInputStream;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

/** The same events must give the same answers as the Python tracker. compare/export_python.py saved those answers. */
class ParityTest {
    static JsonNode python;
    static List<Rule> rules;

    @BeforeAll
    static void load() throws IOException {
        try (var in = new GZIPInputStream(ParityTest.class.getResourceAsStream("/python-answers.json.gz"))) {
            python = JsonHttp.JSON.readTree(in);
        }
        rules = learn(python.path("histories").get(1));
    }

    static List<Rule> learn(JsonNode history) {
        return PatternLearner.learn(Setup.read(history.path("events")), Setup.CFG.zone(), Map.of());
    }

    /** Through text, so that number types do not matter. */
    static JsonNode json(Object o) throws IOException {
        return JsonHttp.JSON.readTree(JsonHttp.JSON.writeValueAsString(o));
    }

    @Test
    void learnsTheSameLimits() throws IOException {
        int n = 0;
        for (JsonNode h : python.path("histories")) {
            JsonNode mine = json(learn(h));
            for (int i = 0; i < h.path("rules").size(); i++, n++) {
                assertEquals(h.path("rules").get(i), mine.get(i), "history " + h.path("seed"));
            }
            assertEquals(h.path("rules").size(), mine.size());
        }
        assertEquals(96, n);
    }

    @Test
    void givesTheSameReportTextsAndPage() throws IOException {
        Explainer explainer = new Explainer(Setup.CFG);
        int files = 0, problems = 0, pages = 0;
        for (JsonNode s : python.path("scenarios")) {
            JsonNode day = python.path("days").get(s.path("day_index").asInt());
            String where = day.path("name").asText() + " at " + s.path("time").asText();
            LocalDate date = LocalDate.parse(s.path("day").asText());
            Report rep = Checker.checkDay(Setup.CFG, rules, date, Setup.at(date, s.path("time").asText()),
                    day.path("events").isNull() ? null : Setup.read(day.path("events")));
            JsonNode expected = s.path("report");
            ObjectNode mine = (ObjectNode) json(rep);
            mine.remove(List.of("counts", "summary", "summary_by"));
            mine.path("problems").forEach(p -> ((ObjectNode) p).remove(List.of("reason", "next_step", "explained_by")));
            for (int i = 0; i < expected.path("files").size(); i++) {
                assertEquals(expected.path("files").get(i), mine.path("files").get(i), where);
            }
            assertEquals(expected, mine, where);

            explainer.addTexts(rep, Map.of());
            assertEquals(s.path("texts").path("counts").asText(), rep.counts, where);
            for (int i = 0; i < rep.problems.size(); i++) {
                JsonNode texts = s.path("texts").path("problems").get(i);
                assertEquals(List.of(texts.get(0).asText(), texts.get(1).asText()), List.of(rep.problems.get(i).reason, rep.problems.get(i).nextStep), where);
            }
            if (s.has("html")) {
                assertEquals(s.path("html").asText(), Page.day(rep, List.of(new Monitor.Alert("06:00", "A <b> & 'c'")), true, null), where);
                pages++;
            }
            files += rep.files.size();
            problems += rep.problems.size();
        }
        assertEquals(python.path("learned_html").asText(), Page.learned(rules, 42));
        System.out.printf("Same as Python: %d checks, %d files, %d problems, %d pages%n", python.path("scenarios").size(), files, problems, pages);
        assertTrue(files > 5000 && problems > 500 && pages > 200);
    }

    @Test
    void theAnswersCoverEveryCauseAndStatus() {
        List<String> causes = new ArrayList<>(), statuses = new ArrayList<>();
        python.path("scenarios").forEach(s -> s.path("report").path("files").forEach(f -> {
            causes.add(f.path("cause").asText());
            statuses.add(f.path("status").asText());
        }));
        assertTrue(causes.containsAll(List.of("never_arrived", "arrived_late", "source_not_ready", "wrong_date", "login", "connection", "empty", "too_small", "process_error",
                "process_stuck", "process_not_started", "process_slow", "size_mismatch", "deliver_not_started", "deliver_slow", "no_events", "elastic_unreadable")));
        assertTrue(statuses.containsAll(List.of("on_time", "late", "missing", "failed", "waiting", "unknown")));
    }
}
