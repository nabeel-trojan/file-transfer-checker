package filetracker.demo;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import filetracker.demo.FakeEvents.Fake;
import filetracker.tracker.Checker;
import filetracker.tracker.ElasticEvents;
import filetracker.tracker.Event;
import filetracker.tracker.JsonHttp;
import filetracker.tracker.Monitor;
import filetracker.tracker.PatternLearner;
import filetracker.tracker.Report;
import filetracker.tracker.Rule;
import filetracker.tracker.TrackerConfig;
import io.quarkus.runtime.StartupEvent;
import jakarta.annotation.Priority;
import jakarta.enterprise.context.ApplicationScoped;
import jakarta.enterprise.event.Observes;
import java.io.IOException;
import java.net.URI;
import java.time.Duration;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.eclipse.microprofile.config.inject.ConfigProperty;
import org.jboss.logging.Logger;

/**
 * DEMO ONLY, and off unless demo.enabled=true. Loads fake history into the local Elastic and gives the page demo buttons.
 * It plays the part of the services and the events handler. The tracker itself only reads Elastic.
 * It replaces the demo index each time it starts, so it refuses any Elastic that is not on this computer.
 */
@ApplicationScoped
public class Demo {
    private static final Logger LOG = Logger.getLogger(Demo.class);
    private static final Duration PLAY_FROM = Duration.ofHours(5), CHECK_AT = Duration.ofHours(12); // demo clock
    private static final Duration PER_TICK = Duration.ofMinutes(6); // playing the day takes about 70 seconds
    private static final long TICK_MS = 1000;

    private final TrackerConfig cfg;
    private final Monitor monitor;
    private final boolean enabled;
    private final JsonHttp http = new JsonHttp(null);
    private final OffsetDateTime midnight;
    private volatile OffsetDateTime now;

    // Guarded by this object, together with the writes to Elastic
    private String name = "normal";
    private int run;
    private boolean playing;
    private final Set<String> removed = new HashSet<>();

    public record State(List<Button> cases, String name, boolean playing, String note) {
    }

    public record Button(String id, String label, String about) {
    }

    public Demo(TrackerConfig cfg, Monitor monitor, @ConfigProperty(name = "demo.enabled") boolean enabled) {
        this.cfg = cfg;
        this.monitor = monitor;
        this.enabled = enabled;
        LocalDate day = LocalDate.now(cfg.zone());
        while (day.getDayOfWeek().getValue() > 5) { // some files do not come at the weekend, so show the last working day
            day = day.minusDays(1);
        }
        midnight = day.atStartOfDay().atOffset(cfg.zone());
        now = midnight.plus(CHECK_AT);
    }

    boolean enabled() {
        return enabled;
    }

    static void refuseIfNotLocal(String url) {
        if (!Set.of("localhost", "127.0.0.1").contains(String.valueOf(URI.create(url).getHost()))) {
            throw new IllegalStateException("The demo refuses to run: " + url + " is not on this computer.");
        }
    }

    void start(@Observes @Priority(100) StartupEvent e) throws IOException, InterruptedException { // before the tracker starts
        if (!enabled) {
            return;
        }
        refuseIfNotLocal(cfg.elastic().url());
        monitor.replay(() -> now);
        waitForElastic();
        seed();
        load("normal");
        monitor.prepareTexts(reports());
        LOG.info("The AI is writing its texts for the demo cases in the background. Texts from earlier runs today are reused.");
    }

    // ---- Elastic. Only the demo writes ----

    private JsonNode es(String method, String path, Object body) throws IOException {
        String type = body instanceof String ? "application/x-ndjson" : "application/json";
        return http.call(method, cfg.elastic().url().replaceAll("/+$", "") + path, body, Map.of("Content-Type", type), Duration.ofSeconds(60));
    }

    private void waitForElastic() throws InterruptedException {
        for (int i = 0; i < 60; i++) {
            try {
                es("GET", "/_cluster/health?wait_for_status=yellow&timeout=5s", null);
                return;
            } catch (IOException e) {
                LOG.info("Waiting for Elastic...");
                Thread.sleep(3000);
            }
        }
        throw new IllegalStateException("Elastic did not start. Run: docker compose up -d");
    }

    private void seed() throws IOException {
        String index = "/" + cfg.elastic().index();
        try {
            es("DELETE", index, null);
        } catch (JsonHttp.StatusException e) {
            if (e.code != 404) {
                throw e;
            }
        }
        Map<String, Object> fields = new LinkedHashMap<>();
        fields.put("@timestamp", Map.of("type", "date"));
        for (String k : List.of("uuid", "service", "source", "destination", "file", "stage", "event")) {
            fields.put(k, Map.of("type", "keyword"));
        }
        fields.put("message", Map.of("type", "text"));
        fields.put("bytes", Map.of("type", "long"));
        fields.put("demo", Map.of("type", "boolean"));
        es("PUT", index, Map.of("settings", Map.of("number_of_replicas", 0), "mappings", Map.of("properties", fields)));
        List<Fake> history = history();
        add(history);
        LOG.infof("Loaded %d past events (%d days) into Elastic.", history.size(), cfg.historyDays());
    }

    private List<Fake> history() {
        return FakeEvents.makeHistory(midnight.toLocalDate(), cfg.historyDays(), cfg.zone(), 1);
    }

    private void add(List<Fake> events) throws IOException {
        if (events.isEmpty()) {
            return;
        }
        StringBuilder lines = new StringBuilder();
        for (Fake e : events) {
            try {
                lines.append("{\"index\":{}}\n").append(JsonHttp.JSON.writeValueAsString(e.doc())).append('\n');
            } catch (JsonProcessingException x) {
                throw new IllegalStateException(x);
            }
        }
        if (es("POST", "/" + cfg.elastic().index() + "/_bulk?refresh=true", lines.toString()).path("errors").asBoolean(true)) {
            throw new IOException("Elastic refused some events");
        }
    }

    private void delete(Map<String, Object> query) throws IOException {
        es("POST", "/" + cfg.elastic().index() + "/_delete_by_query?refresh=true&conflicts=proceed", Map.of("query", query));
    }

    // ---- The buttons ----

    private List<Fake> between(List<Fake> events, OffsetDateTime start, OffsetDateTime end) {
        return events.stream().filter(e -> e.t().isAfter(start.toInstant()) && !e.t().isAfter(end.toInstant()) && !removed.contains(e.uuid())).toList();
    }

    private void begin(String newName, boolean play) throws IOException {
        run++;
        name = newName;
        playing = play;
        removed.clear();
        monitor.setChanging(play);
        delete(Map.of("range", Map.of("@timestamp", Map.of("gte", midnight.toInstant().toString()))));
        monitor.resetAlerts();
    }

    /** Shows one case at 12:00. */
    void load(String newName) throws IOException {
        List<Fake> events = FakeEvents.makeCase(newName, midnight.toLocalDate(), cfg.zone()); // refuses an unknown name before anything changes
        synchronized (this) {
            begin(newName, false);
            now = midnight.plus(CHECK_AT);
            add(between(events, midnight, now));
        }
        monitor.check();
    }

    /** Sends the chosen day to Elastic event by event. */
    void play() throws IOException {
        int mine;
        List<Fake> events;
        synchronized (this) {
            begin(name, true);
            mine = run;
            events = FakeEvents.makeCase(name, midnight.toLocalDate(), cfg.zone());
            now = midnight.plus(PLAY_FROM);
        }
        monitor.check();
        Thread.ofPlatform().daemon().name("demo-play").start(() -> tick(mine, events));
    }

    private void tick(int mine, List<Fake> events) {
        OffsetDateTime end = midnight.plus(CHECK_AT);
        try {
            while (now.isBefore(end)) {
                Thread.sleep(TICK_MS);
                synchronized (this) {
                    if (mine != run) {
                        return;
                    }
                    OffsetDateTime later = now.plus(PER_TICK);
                    later = later.isAfter(end) ? end : later;
                    add(between(events, now, later));
                    now = later;
                }
                monitor.check();
            }
        } catch (IOException e) {
            LOG.errorf("The demo day stopped: %s", e.getMessage());
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        } finally {
            synchronized (this) {
                if (mine == run) {
                    playing = false;
                    monitor.setChanging(false);
                }
            }
        }
    }

    /** Deletes the events of one file that has arrived, so it becomes missing. */
    void remove(String file) throws IOException {
        synchronized (this) {
            String uuid = monitor.uuidOf(file).orElseThrow(() -> new IllegalArgumentException("That file has not arrived yet."));
            removed.add(uuid);
            delete(Map.of("term", Map.of("uuid", uuid)));
        }
        monitor.check();
    }

    synchronized State state() {
        return new State(FakeEvents.CASES.stream().map(c -> new Button(c.id(), c.label(), c.about())).toList(), name, playing, FakeEvents.findCase(name).about());
    }

    // ---- AI texts in advance ----

    private List<Event> read(List<Fake> events) {
        return events.stream().map(e -> ElasticEvents.event(cfg.elastic(), JsonHttp.JSON.valueToTree(e.doc()))).toList();
    }

    /** Every demo case, checked in memory, so the AI texts can be written before the demo starts. */
    private List<Report> reports() {
        LocalDate day = midnight.toLocalDate();
        List<Rule> rules = PatternLearner.learn(read(history()), cfg.zone(), cfg.overrides());
        return FakeEvents.CASES.stream().map(c -> Checker.checkDay(cfg, rules, day, midnight.plus(CHECK_AT), read(FakeEvents.makeCase(c.id(), day, cfg.zone())))).toList();
    }
}
