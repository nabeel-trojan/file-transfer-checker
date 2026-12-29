package filetracker.tracker;

import static filetracker.tracker.Setup.CFG;
import static filetracker.tracker.Setup.DAY;
import static filetracker.tracker.Setup.at;
import static filetracker.tracker.Setup.read;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.sun.net.httpserver.HttpServer;
import filetracker.demo.FakeEvents;
import filetracker.demo.FakeEvents.Flow;
import filetracker.tracker.Report.TrackedFile;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDate;
import java.time.LocalTime;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.stream.Collectors;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;

/** The tests of the Python version, on events made by the Java demo. They need no Elastic and no AI. */
class TrackerTest {
    static final List<Rule> RULES = PatternLearner.learn(read(FakeEvents.makeHistory(DAY, 42, CFG.zone(), 1)), CFG.zone(), Map.of());

    /** Fault to the answer the tracker must give: status, stage, cause. */
    static final Map<String, List<String>> TRUTH = new LinkedHashMap<>();

    static {
        String[] rows = {"ok on_time - -", "retry_ok on_time - -", "deliver_retry on_time - -", "missing missing pull never_arrived", "late late pull arrived_late",
            "not_ready missing pull source_not_ready", "wrong_date missing pull wrong_date", "login failed pull login", "network failed pull connection",
            "empty failed pull empty", "small failed pull too_small", "process_error failed process process_error", "process_stuck failed process process_stuck",
            "process_never failed process process_not_started", "process_slow late process process_slow", "deliver_error failed deliver connection",
            "deliver_partial failed deliver size_mismatch", "deliver_never failed deliver deliver_not_started", "deliver_slow late deliver deliver_slow"};
        for (String row : rows) {
            String[] w = row.split(" ");
            TRUTH.put(w[0], List.of(w[1], w[2], w[3]));
        }
    }

    static Report day(Map<String, String> faults, String now, int seed) {
        return Checker.checkDay(CFG, RULES, DAY, at(now), read(FakeEvents.makeDay(DAY, faults, CFG.zone(), seed, null)));
    }

    static Report demo(String name, String now) {
        return Checker.checkDay(CFG, RULES, DAY, at(now), read(FakeEvents.makeCase(name, DAY, CFG.zone())));
    }

    static String nameOf(String id) {
        return FakeEvents.FLOWS.stream().filter(f -> f.id().equals(id)).findFirst().orElseThrow().name();
    }

    static TrackedFile one(Report rep, String id) {
        return rep.files.stream().filter(f -> PatternLearner.fileType(f.file).equals(nameOf(id))).findFirst().orElseThrow();
    }

    static int minutes(String hhmm) {
        return LocalTime.parse(hhmm).toSecondOfDay() / 60;
    }

    // ---- Learning ----

    @Test
    void learnsTheRealBehaviourOnManyHistories() {
        for (int seed = 0; seed < 20; seed++) {
            List<Event> history = read(FakeEvents.makeHistory(DAY, 42, CFG.zone(), seed));
            Map<String, Rule> got = PatternLearner.learn(history, CFG.zone(), Map.of()).stream().collect(Collectors.toMap(r -> r.type, r -> r));
            for (Flow f : FakeEvents.FLOWS) {
                if (f.id().equals("loyalty")) { // six days are too few to be accurate, which is why it is not trusted yet
                    continue;
                }
                Rule r = got.get(f.name());
                String where = seed + " " + f.id();
                assertTrue(Math.abs(minutes(r.usualArrival) - minutes(f.arrives())) <= 4, where);
                assertTrue(minutes(r.expectedBy) - minutes(f.arrives()) <= f.spread() * 1.2 + 2, where);
                assertTrue(Math.abs((double) r.usualKb / f.kb() - 1) < .1, where);
                assertTrue(Math.abs(r.processUsualMin - f.process()) <= 1, where);
                for (int w = 0; w < 7; w++) {
                    // By chance a file can be missing on 3 of the 6 Sundays. Then leaving out Sunday is right.
                    int weekday = w;
                    long came = history.stream().filter(e -> PatternLearner.fileType(e.file()).equals(f.name()) && "pull".equals(e.stage()))
                            .map(e -> e.t().atOffset(CFG.zone()).toLocalDate()).filter(d -> PatternLearner.weekday(d) == weekday).distinct().count();
                    assertEquals(f.days().contains(w) && came >= 4, r.days.contains(w), where + " weekday " + w + " came " + came + " of 6");
                }
                assertEquals(f.shift(), r.dateShift, where);
                assertTrue(r.ready, where);
            }
            assertFalse(got.get("LOYALTY_{date}.csv").ready);
        }
    }

    @Test
    void fileTypes() {
        assertEquals("PAY_{date}_01.csv", PatternLearner.fileType("PAY_20261229_01.csv"));
        assertEquals("X-{date-}-{seq}.txt", PatternLearner.fileType("X-2026-12-29-004182.txt"));
    }

    @Test
    void aPersonCanCorrectALimit() {
        TrackerConfig cfg = Setup.config(Map.of("tracker.overrides.\"STMT_{date}.txt\".alert-after", "09:00"));
        List<Rule> corrected = PatternLearner.learn(read(FakeEvents.makeHistory(DAY, 42, CFG.zone(), 1)), cfg.zone(), cfg.overrides()).stream().filter(r -> r.corrected).toList();
        assertEquals(List.of("Bank 09:00"), corrected.stream().map(r -> r.source + " " + r.alertAfter).toList());
    }

    // ---- Rules ----

    @Test
    void everyFaultIsFound() {
        int n = 0;
        List<String> faults = List.copyOf(TRUTH.keySet());
        for (int seed = 0; seed < 200; seed++) {
            Random rnd = new Random(seed);
            for (Flow f : FakeEvents.FLOWS) {
                if (f.id().equals("loyalty")) {
                    continue;
                }
                String fault = faults.get(rnd.nextInt(faults.size()));
                TrackedFile got = one(day(Map.of(f.id(), fault), "23:00", seed), f.id());
                assertEquals(TRUTH.get(fault), Stream.of(got.status, got.stage, got.cause).map(x -> x == null ? "-" : x).toList(), seed + " " + f.id() + " " + fault + " " + got.evidence);
                n++;
            }
        }
        assertEquals(3000, n);
    }

    @Test
    void normalDaysRaiseFewFalseAlarms() {
        List<String> wrong = new ArrayList<>();
        for (int seed = 0; seed < 200; seed++) {
            for (TrackedFile f : day(Map.of(), "23:00", seed).files) {
                if (!f.status.equals("on_time")) {
                    wrong.add(seed + " " + f.file + " " + f.evidence);
                }
            }
        }
        assertTrue(wrong.size() <= 3, wrong.size() + " " + wrong);
    }

    @Test
    void waitingUntilTheLearnedLimit() {
        String limit = RULES.stream().filter(r -> r.type.equals(nameOf("bank_stmt"))).findFirst().orElseThrow().alertAfter;
        Map<String, String> missing = Map.of("bank_stmt", "missing");
        assertEquals("waiting", one(day(missing, limit, 0), "bank_stmt").status);
        assertEquals("missing", one(day(missing, LocalTime.parse(limit).plusMinutes(1).toString(), 0), "bank_stmt").status);
    }

    @Test
    void newFileTypeIsNotReportedMissing() {
        assertTrue(day(Map.of("loyalty", "missing"), "23:00", 0).files.stream().noneMatch(f -> f.file.contains("LOYALTY")));
    }

    @Test
    void noEventsMeansUnknown() {
        assertEquals(List.of("unknown"), Checker.checkDay(CFG, RULES, DAY, at("20:00"), List.of()).files.stream().map(f -> f.status).distinct().toList());
        Report off = Checker.checkDay(CFG, RULES, DAY, at("20:00"), null);
        assertEquals(List.of("elastic_unreadable"), off.files.stream().map(f -> f.cause).distinct().toList());
        assertEquals(1, off.problems.size());
    }

    // ---- Demo cases ----

    static List<String> shape(String name) {
        return demo(name, "12:00").problems.stream().map(p -> String.join(" ", p.status, p.stage, p.cause, "" + p.files.size(), p.scope)).toList();
    }

    @Test
    void demoCases() {
        assertEquals(List.of(), shape("normal"));
        assertEquals(List.of("missing pull never_arrived 1 file"), shape("easy"));
        assertEquals(List.of("failed pull empty 1 file", "late pull arrived_late 1 file"), shape("medium"));
        assertEquals(List.of("failed pull login 5 source"), shape("hard"));
        Report stuck = demo("stuck", "12:00");
        assertEquals(List.of("processor_down service"), stuck.problems.stream().map(p -> p.cause + " " + p.scope).toList());
        assertTrue(stuck.problems.getFirst().files.size() >= 6);
    }

    @Test
    void demoCasesAreRightOnAnyWorkingDay() { // the fake data is different on every date
        for (LocalDate d = DAY; d.isBefore(DAY.plusDays(60)); d = d.plusDays(1)) {
            if (PatternLearner.weekday(d) > 4) {
                continue;
            }
            LocalDate date = d;
            List<Rule> rules = PatternLearner.learn(read(FakeEvents.makeHistory(d, 42, CFG.zone(), 1)), CFG.zone(), Map.of());
            Map<String, String> expected = Map.of("normal", "", "easy", "never_arrived 1", "medium", "empty 1, arrived_late 1", "hard", "login 5", "stuck", "processor_down");
            expected.forEach((name, shape) -> {
                Report rep = Checker.checkDay(CFG, rules, date, at(date, "12:00"), read(FakeEvents.makeCase(name, date, CFG.zone())));
                String got = rep.problems.stream().map(p -> p.cause + " " + p.files.size()).collect(Collectors.joining(", "));
                assertTrue(name.equals("stuck") ? got.matches("processor_down \\d+") : got.equals(shape), date + " " + name + ": " + got);
            });
        }
    }

    @Test
    void fileIsFollowedByUuidWhenItsNameChanges() {
        TrackedFile f = one(demo("normal", "12:00"), "payroll");
        assertEquals("on_time PAYROLL_20261229.xml", f.status + " " + f.deliveredAs);
    }

    @Test
    void wholeDayAlertsOncePerProblem() {
        Map<String, Integer> expected = Map.of("normal", 0, "easy", 1, "medium", 3); // the late file is first missing, then late
        expected.forEach((name, count) -> {
            Monitor m = new Monitor(Setup.config(Map.of("tracker.ai-cache-file", "target/none.json")), null, new Explainer(CFG));
            for (LocalTime t = LocalTime.of(5, 0); !t.isAfter(LocalTime.of(12, 0)); t = t.plusMinutes(6)) {
                m.alert(demo(name, t.toString()));
            }
            assertEquals(count, m.alerts().size(), name + " " + m.alerts());
        });
    }

    // ---- AI ----

    interface Body {
        void run(TrackerConfig cfg) throws IOException;
    }

    static void withAi(String answer, Body body) throws IOException {
        HttpServer s = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        s.createContext("/", x -> {
            x.getRequestBody().readAllBytes();
            byte[] b = JsonHttp.JSON.writeValueAsBytes(Map.of("message", Map.of("content", answer)));
            x.sendResponseHeaders(200, b.length);
            x.getResponseBody().write(b);
            x.close();
        });
        s.start();
        try {
            body.run(Setup.config(Map.of("tracker.ollama.url", "http://127.0.0.1:" + s.getAddress().getPort())));
        } finally {
            s.stop(0);
        }
    }

    @Test
    void aiTextIsUsedEscapedAndCannotChangeAStatus() throws IOException {
        withAi("{\"reason\":\"R <script>\",\"next_step\":\"N\",\"summary\":\"S\",\"status\":\"on_time\"}", cfg -> {
            Explainer ai = new Explainer(cfg);
            Report rep = demo("medium", "12:00");
            List<String> before = rep.files.stream().map(f -> f.status).toList();
            Map<String, Map<String, String>> cache = new HashMap<>();
            for (Explainer.Task t : ai.tasks(rep)) {
                cache.put(ai.cacheKey(t), ai.ask(t.prompt(), t.fields()));
            }
            ai.addTexts(rep, cache);
            assertEquals(before, rep.files.stream().map(f -> f.status).toList());
            assertEquals("S N", rep.summary + " " + rep.problems.getFirst().nextStep);
            String html = Page.day(rep, List.of(), false, null);
            assertTrue(html.contains("R &lt;script&gt;") && !html.contains("<script>"));
        });
    }

    @Test
    void badAnswerIsRefused() throws IOException {
        for (String bad : List.of("sorry, no JSON", "{\"reason\": ", "{\"reason\":\"\"}", "{\"other\":\"x\"}", "{\"reason\":\"" + "x".repeat(701) + "\"}", "{broken}")) {
            withAi(bad, cfg -> assertThrows(Explainer.BadAnswer.class, () -> new Explainer(cfg).ask("x", List.of("reason")), bad));
        }
    }

    @Test
    void aiThatIsOffIsAnIoError() {
        TrackerConfig cfg = Setup.config(Map.of("tracker.ollama.url", "http://127.0.0.1:1"));
        assertThrows(IOException.class, () -> new Explainer(cfg).ask("x", List.of("reason")));
    }

    @Test
    void standardTextExistsForEveryFault() {
        for (String fault : TRUTH.keySet()) {
            Report rep = day(Map.of("stock", fault), "23:00", 0);
            new Explainer(CFG).addTexts(rep, Map.of());
            assertTrue(rep.problems.stream().noneMatch(p -> p.reason.isBlank() || p.nextStep.isBlank() || p.nextStep.contains("{")), fault);
            assertTrue(Page.day(rep, List.of(), false, "off").contains("On time"));
        }
        assertTrue(Page.learned(RULES, 42).contains("Still learning"));
    }

    // ---- The tracker must not know the demo ----

    @Test
    void trackerNeverUsesTheDemo() throws IOException {
        try (Stream<Path> files = Files.walk(Path.of("src/main/java/filetracker/tracker"))) {
            for (Path p : files.filter(x -> x.toString().endsWith(".java")).toList()) {
                assertFalse(Files.readString(p, StandardCharsets.UTF_8).contains("filetracker.demo"), p.toString());
            }
        }
    }
}
