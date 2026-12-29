package filetracker.tracker;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.enterprise.context.ApplicationScoped;
import java.io.IOException;
import java.time.Duration;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Reads events from Elastic. Read-only: nothing here writes or deletes. */
@ApplicationScoped
public class ElasticEvents {
    private static final Duration TIMEOUT = Duration.ofSeconds(60);
    private final TrackerConfig.Elastic cfg;
    private final JsonHttp http;
    private final Map<String, String> headers = new HashMap<>();

    public ElasticEvents(TrackerConfig cfg) {
        this.cfg = cfg.elastic();
        this.http = new JsonHttp(this.cfg.caFile().orElse(null));
        String key = System.getenv("ELASTIC_API_KEY"); // never from a file
        if (key != null && !key.isBlank()) {
            headers.put("Authorization", "ApiKey " + key);
        }
    }

    /** All events with start <= time < end, page by page. */
    public List<Event> read(Instant start, Instant end) throws IOException {
        String time = cfg.fields().get("time");
        String pit = call("POST", "/" + cfg.index() + "/_pit?keep_alive=2m", null).path("id").asText();
        List<Event> out = new ArrayList<>();
        JsonNode after = null;
        try {
            while (true) {
                Map<String, Object> body = new LinkedHashMap<>();
                body.put("size", cfg.pageSize());
                body.put("pit", Map.of("id", pit, "keep_alive", "2m"));
                body.put("_source", cfg.fields().values());
                body.put("sort", List.of(Map.of(time, "asc")));
                body.put("query", Map.of("range", Map.of(time, Map.of("gte", start.toString(), "lt", end.toString()))));
                if (after != null) {
                    body.put("search_after", after);
                }
                JsonNode res = call("POST", "/_search", body);
                if (res.path("timed_out").asBoolean() || res.path("_shards").path("failed").asInt() > 0) {
                    throw new IOException("Elastic returned only part of the events");
                }
                pit = res.path("pit_id").asText(pit);
                JsonNode hits = res.path("hits").path("hits");
                for (JsonNode hit : hits) {
                    out.add(event(cfg, hit.path("_source")));
                }
                if (hits.size() < cfg.pageSize()) {
                    return out;
                }
                after = hits.get(hits.size() - 1).path("sort");
            }
        } finally {
            try {
                call("DELETE", "/_pit", Map.of("id", pit)); // closes our search session only
            } catch (IOException e) {
                // It closes by itself after two minutes.
            }
        }
    }

    /** Turns one Elastic record into our own field names, using the mapping in application.properties. */
    public static Event event(TrackerConfig.Elastic cfg, JsonNode src) {
        String file = text(cfg, src, "file", "").replace('\\', '/');
        JsonNode bytes = field(cfg, src, "bytes");
        return new Event(OffsetDateTime.parse(text(cfg, src, "time", "")).toInstant().truncatedTo(ChronoUnit.SECONDS),
                text(cfg, src, "uuid", null), text(cfg, src, "source", "Unknown source"), text(cfg, src, "destination", null),
                file.substring(file.lastIndexOf('/') + 1), ourName(cfg.stageValues(), text(cfg, src, "stage", null)),
                ourName(cfg.eventValues(), text(cfg, src, "event", null)), text(cfg, src, "message", ""), bytes == null ? null : bytes.asLong());
    }

    private static String ourName(Map<String, String> names, String value) {
        return names.entrySet().stream().filter(e -> e.getValue().equals(value)).map(Map.Entry::getKey).findFirst().orElse(null);
    }

    private static String text(TrackerConfig.Elastic cfg, JsonNode src, String name, String otherwise) {
        JsonNode v = field(cfg, src, name);
        return v == null || v.asText().isEmpty() ? otherwise : v.asText();
    }

    /** Finds "a.b" as one name or as b inside a. Null if it is not there. */
    private static JsonNode field(TrackerConfig.Elastic cfg, JsonNode src, String name) {
        String path = cfg.fields().get(name);
        JsonNode v = src.get(path);
        if (v == null) {
            v = src;
            for (String part : path.split("\\.")) {
                v = v.path(part);
            }
        }
        return v.isMissingNode() || v.isNull() ? null : v;
    }

    private JsonNode call(String method, String path, Object body) throws IOException {
        return http.call(method, cfg.url().replaceAll("/+$", "") + path, body, headers, TIMEOUT);
    }
}
