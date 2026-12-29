package filetracker.tracker;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.node.ObjectNode;
import filetracker.tracker.Explainer.Task;
import filetracker.tracker.Report.Problem;
import filetracker.tracker.Report.TrackedFile;
import io.quarkus.runtime.ShutdownEvent;
import io.quarkus.runtime.StartupEvent;
import jakarta.annotation.Priority;
import jakarta.enterprise.context.ApplicationScoped;
import jakarta.enterprise.event.Observes;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.Duration;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.TreeMap;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;
import java.util.function.Supplier;
import org.jboss.logging.Logger;

/** Checks again and again, keeps the last report, sends one alert per problem and asks the AI for texts. It only reads Elastic. */
@ApplicationScoped
public class Monitor {
    private static final Logger LOG = Logger.getLogger(Monitor.class);

    /** A line under "Latest alerts". */
    public record Alert(String time, String text) {
    }

    private record State(String status, String stage) {
    }

    private final TrackerConfig cfg;
    private final ElasticEvents elastic;
    private final Explainer explainer;
    private final Path cacheFile;
    private final List<Thread> threads = new ArrayList<>();
    private final Semaphore aiWake = new Semaphore(0);

    private final Object checkLock = new Object(); // one check at a time; guards learnedFor
    private LocalDate learnedFor;

    private final Object lock = new Object(); // guards everything below
    private List<Rule> rules = List.of();
    private Report rep;
    private final Map<String, State> open = new HashMap<>();
    private final List<Alert> alerts = new ArrayList<>();
    private String alertDay;
    private final Map<String, Map<String, String>> cache = new HashMap<>(); // a null text means: stop asking
    private List<Report> prepare = List.of();

    private volatile String aiError;
    private volatile boolean changing;
    private volatile Supplier<OffsetDateTime> clock;
    private volatile String webhook;

    public Monitor(TrackerConfig cfg, ElasticEvents elastic, Explainer explainer) {
        this.cfg = cfg;
        this.elastic = elastic;
        this.explainer = explainer;
        this.clock = () -> OffsetDateTime.now(cfg.zone());
        this.webhook = cfg.webhookUrl().filter(u -> !u.isBlank()).orElse(null);
        this.cacheFile = Path.of(cfg.aiCacheFile()).toAbsolutePath();
        try {
            cache.putAll(JsonHttp.JSON.readValue(cacheFile.toFile(), new TypeReference<Map<String, Map<String, String>>>() {
            }));
        } catch (IOException e) {
            LOG.debug("No saved AI texts yet");
        }
    }

    // ---- For a replay with another clock (the demo) ----

    /** Uses another clock and never sends alerts to real people. Call it before the tracker starts. */
    public void replay(Supplier<OffsetDateTime> otherClock) {
        clock = otherClock;
        webhook = null;
    }

    /** True while the day is changing quickly: a day summary would be out of date before it is written. */
    public void setChanging(boolean value) {
        changing = value;
        aiWake.release();
    }

    /** Reports whose AI texts should be written early. */
    public void prepareTexts(List<Report> reports) {
        synchronized (lock) {
            prepare = reports;
        }
        aiWake.release();
    }

    public void resetAlerts() {
        synchronized (lock) {
            alertDay = null;
        }
    }

    // ---- Start and stop ----

    void start(@Observes @Priority(5000) StartupEvent e) { // late, so a replay can be set up first
        if (cfg.autostart()) {
            threads.add(Thread.ofPlatform().daemon().name("tracker-check").start(this::checkForever));
            threads.add(Thread.ofPlatform().daemon().name("tracker-ai").start(this::explainForever));
        }
    }

    void stop(@Observes ShutdownEvent e) {
        threads.forEach(Thread::interrupt);
    }

    // ---- Checking ----

    private void checkForever() {
        while (true) {
            long began = System.nanoTime();
            try {
                check();
            } catch (RuntimeException e) { // keep monitoring; the page warns when checks stop
                LOG.error("CHECK FAILED", e);
            }
            try {
                Thread.sleep(Math.max(1000, cfg.checkEverySec() * 1000L - Duration.ofNanos(System.nanoTime() - began).toMillis()));
            } catch (InterruptedException e) {
                return;
            }
        }
    }

    public void check() {
        synchronized (checkLock) {
            OffsetDateTime now = clock.get();
            LocalDate day = now.toLocalDate();
            OffsetDateTime start = day.atStartOfDay().atOffset(cfg.zone());
            List<Event> events = null;
            try {
                if (!day.equals(learnedFor)) { // once a day, so new habits are picked up
                    List<Rule> learned = PatternLearner.learn(elastic.read(start.minusDays(cfg.historyDays()).toInstant(), start.toInstant()), cfg.zone(), cfg.overrides());
                    synchronized (lock) {
                        rules = learned;
                    }
                    learnedFor = day;
                }
                events = elastic.read(start.toInstant(), start.plusDays(1).toInstant());
            } catch (IOException | RuntimeException e) { // any failure means "no evidence"; it is shown, never hidden
                LOG.errorf("Could not read Elastic: %s", e);
            }
            Report fresh = Checker.checkDay(cfg, rules, day, now, events);
            synchronized (lock) {
                rep = fresh;
                alert(fresh);
            }
        }
        aiWake.release();
    }

    /** One alert when a problem starts or changes, and one when it is solved. */
    void alert(Report r) {
        synchronized (lock) {
            if (!r.day.equals(alertDay)) {
                open.clear();
                alerts.clear();
                alertDay = r.day;
            }
            explainer.addTexts(r, cache);
            Map<String, State> now = new HashMap<>();
            for (Problem p : r.problems) {
                State state = new State(p.status, p.stage);
                p.files.forEach(name -> now.put(name, state));
                List<String> fresh = p.files.stream().filter(name -> !state.equals(open.get(name))).toList();
                if (!fresh.isEmpty()) {
                    send(r.clock(), "%s: %s from %s at %s. Next step: %s".formatted(p.status.toUpperCase(),
                            fresh.size() == 1 ? fresh.getFirst() : fresh.size() + " files", p.source, p.stage, p.nextStep));
                }
            }
            for (TrackedFile f : r.files) {
                if (f.status.equals("on_time") && open.remove(f.file) != null) {
                    send(r.clock(), "SOLVED: " + f.file + " was delivered.");
                }
            }
            // Files that are only waiting for a retry stay in `open`, so the same problem is not announced twice.
            open.putAll(now);
        }
    }

    private void send(String time, String text) {
        alerts.add(new Alert(time, text));
        if (alerts.size() > 50) {
            alerts.removeFirst();
        }
        String url = webhook;
        if (url != null) {
            Thread.ofVirtual().start(() -> {
                try {
                    new JsonHttp(null).post(url, Map.of("text", text));
                } catch (IOException e) {
                    LOG.warnf("Alert not delivered: %s", e.getMessage());
                }
            });
        }
    }

    // ---- AI texts ----

    private Task nextTask() {
        synchronized (lock) {
            List<Report> all = new ArrayList<>();
            if (rep != null) {
                all.add(rep); // what is on the page goes first
            }
            all.addAll(prepare);
            for (Report r : all) {
                for (Task t : explainer.tasks(r)) {
                    boolean tooEarly = t.item().equals(Explainer.SUMMARY) && r == rep && changing;
                    if (!tooEarly && !cache.containsKey(explainer.cacheKey(t))) {
                        return t;
                    }
                }
            }
            return null;
        }
    }

    /** One AI call at a time, because a laptop cannot do more. The page shows standard text until then. */
    private void explainForever() {
        Set<String> bad = new HashSet<>();
        while (!Thread.currentThread().isInterrupted()) {
            try {
                Task task = nextTask();
                if (task == null) {
                    if (aiWake.tryAcquire(5, TimeUnit.SECONDS)) {
                        aiWake.drainPermits();
                    }
                    continue;
                }
                if (explainer.chatting()) {
                    Thread.sleep(300);
                    continue;
                }
                String key = explainer.cacheKey(task);
                Map<String, String> answer;
                try {
                    answer = explainer.ask(task.prompt(), task.fields());
                    aiError = null;
                } catch (IOException e) { // server off, model missing or timeout
                    aiError = String.valueOf(e);
                    LOG.warnf("The AI is not available: %s", e);
                    Thread.sleep(20_000);
                    continue;
                } catch (Explainer.BadAnswer e) {
                    LOG.warnf("AI answer not usable (%s)", e.getMessage());
                    if (bad.add(key)) {
                        continue;
                    }
                    answer = null; // stop asking; the standard text stays
                }
                synchronized (lock) {
                    cache.put(key, answer);
                    save();
                }
            } catch (InterruptedException e) {
                return;
            } catch (IOException | RuntimeException e) {
                LOG.error("AI texts could not be saved or used", e);
                try {
                    Thread.sleep(5000);
                } catch (InterruptedException stop) {
                    return;
                }
            }
        }
    }

    private void save() throws IOException {
        Map<String, Map<String, String>> good = new TreeMap<>();
        cache.forEach((k, v) -> {
            if (v != null) {
                good.put(k, v);
            }
        });
        Files.createDirectories(cacheFile.getParent());
        Path tmp = cacheFile.resolveSibling(cacheFile.getFileName() + ".tmp");
        JsonHttp.JSON.writerWithDefaultPrettyPrinter().writeValue(tmp.toFile(), good);
        Files.move(tmp, cacheFile, StandardCopyOption.REPLACE_EXISTING);
    }

    // ---- For the page ----

    /** What the page shows. day and learned are ready-made HTML. */
    public Map<String, Object> page() {
        synchronized (lock) {
            if (rep == null) {
                return Map.of("ready", false);
            }
            explainer.addTexts(rep, cache);
            boolean waiting = explainer.tasks(rep).stream().anyMatch(t -> !cache.containsKey(explainer.cacheKey(t)));
            return Map.of("ready", true, "day", Page.day(rep, alerts, waiting, aiError), "learned", Page.learned(rules, cfg.historyDays()),
                    "files", rep.files.stream().filter(f -> f.uuid != null).map(f -> f.file).toList());
        }
    }

    /** The full report with the learned limits, as data. */
    public ObjectNode report() {
        synchronized (lock) {
            if (rep == null) {
                return JsonHttp.JSON.createObjectNode();
            }
            explainer.addTexts(rep, cache);
            ObjectNode out = JsonHttp.JSON.valueToTree(rep);
            out.set("learned", JsonHttp.JSON.valueToTree(rules));
            return out;
        }
    }

    /** The UUID of a file that has arrived today. */
    public Optional<String> uuidOf(String file) {
        synchronized (lock) {
            return rep == null ? Optional.empty() : rep.files.stream().filter(f -> f.file.equals(file) && f.uuid != null).map(f -> f.uuid).findFirst();
        }
    }

    List<Alert> alerts() {
        synchronized (lock) {
            return List.copyOf(alerts);
        }
    }
}
