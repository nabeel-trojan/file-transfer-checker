package filetracker.tracker;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import filetracker.demo.FakeEvents;
import java.io.IOException;
import java.time.Duration;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.Test;

/** Reads from a real local Elastic, in an index of its own that is deleted afterwards. Skipped if Elastic is not running. */
class ElasticEventsTest {
    static final String URL = "http://localhost:9200", INDEX = "file-tracker-junit-" + System.nanoTime();

    static void es(String method, String path, Object body) throws IOException {
        new JsonHttp(null).call(method, URL + path, body, Map.of("Content-Type", body instanceof String ? "application/x-ndjson" : "application/json"), Duration.ofSeconds(30));
    }

    @Test
    void readsAllPagesWithinTheTimes() throws IOException {
        try {
            es("GET", "/", null);
        } catch (IOException e) {
            Assumptions.abort("Elastic is not running");
        }
        List<FakeEvents.Fake> fake = FakeEvents.makeHistory(Setup.DAY, 42, Setup.CFG.zone(), 1);
        StringBuilder lines = new StringBuilder();
        for (FakeEvents.Fake f : fake) {
            lines.append("{\"index\":{}}\n").append(JsonHttp.JSON.writeValueAsString(f.doc())).append('\n');
        }
        try {
            es("PUT", "/" + INDEX, Map.of("settings", Map.of("number_of_replicas", 0)));
            es("POST", "/" + INDEX + "/_bulk?refresh=true", lines.toString());
            ElasticEvents elastic = new ElasticEvents(Setup.config(Map.of("tracker.elastic.index", INDEX, "tracker.elastic.page-size", "400")));
            OffsetDateTime end = Setup.at("00:00"), start = end.minusDays(42);
            List<Event> got = elastic.read(start.toInstant(), end.toInstant());
            assertEquals(fake.size(), got.size());
            assertEquals(JsonHttp.JSON.writeValueAsString(PatternLearner.learn(Setup.read(fake), Setup.CFG.zone(), Map.of())),
                    JsonHttp.JSON.writeValueAsString(PatternLearner.learn(got, Setup.CFG.zone(), Map.of())));
            long week = fake.stream().filter(f -> !f.t().isBefore(end.minusDays(7).toInstant())).count();
            assertEquals(week, elastic.read(end.minusDays(7).toInstant(), end.toInstant()).size());
        } finally {
            es("DELETE", "/" + INDEX, null);
        }
        assertThrows(IOException.class, () -> new ElasticEvents(Setup.config(Map.of("tracker.elastic.index", INDEX))).read(Setup.at("00:00").toInstant(), Setup.at("12:00").toInstant()));
    }
}
