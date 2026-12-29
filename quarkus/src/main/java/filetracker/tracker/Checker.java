package filetracker.tracker;

import static filetracker.tracker.PatternLearner.fileType;
import static filetracker.tracker.PatternLearner.firstOf;
import static filetracker.tracker.PatternLearner.firstOk;
import static filetracker.tracker.PatternLearner.journeys;
import static filetracker.tracker.PatternLearner.nameDate;

import filetracker.tracker.PatternLearner.Key;
import filetracker.tracker.Report.Problem;
import filetracker.tracker.Report.StageState;
import filetracker.tracker.Report.TrackedFile;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.LocalTime;
import java.time.OffsetDateTime;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Comparator;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.function.Function;
import java.util.regex.Pattern;
import java.util.stream.Collectors;

/**
 * The rules. No AI here: the same events always give the same status.
 * Each file goes through pull, process and deliver and is followed by its UUID. We report the FIRST stage that broke.
 * The limits are learned from past events (PatternLearner), not typed in.
 * Statuses: on_time, late, missing, failed, waiting (still has time), unknown (no events to judge by).
 */
public final class Checker {
    static final List<String> PROBLEMS = List.of("missing", "failed", "late", "unknown");
    static final List<String> STAGES = List.of("pull", "process", "deliver");
    static final int GROUP_SIZE = 3; // this many files with the same problem become one problem with a common cause
    /** When a whole service stops, some files are "not started" and one may be "not finished". Both mean the same. */
    private static final Map<String, String> SERVICE_CAUSES = Map.of(
            "process_stuck", "processor_down", "process_not_started", "processor_down",
            "deliver_not_started", "delivery_down", "deliver_stuck", "delivery_down");
    private static final DateTimeFormatter HHMM = DateTimeFormatter.ofPattern("HH:mm");
    private static final Pattern LOGIN = Pattern.compile("permission denied|login|auth|password|publickey");
    private static final Pattern NOT_THERE = Pattern.compile("no such file|not found");
    private static final Pattern CONNECTION = Pattern.compile("timed? ?out|refused|reset|unreachable|connect");

    private final Map<String, String> owners;
    private final LocalDate day;
    private final OffsetDateTime now;

    private Checker(TrackerConfig cfg, LocalDate day, OffsetDateTime now) {
        this.owners = cfg.owners();
        this.day = day;
        this.now = now;
    }

    static String errorCause(String message, String otherwise) {
        String m = message.toLowerCase();
        return LOGIN.matcher(m).find() ? "login" : NOT_THERE.matcher(m).find() ? "source_not_ready"
                : CONNECTION.matcher(m).find() ? "connection" : otherwise;
    }

    /** events is null if Elastic could not be read. */
    public static Report checkDay(TrackerConfig cfg, List<Rule> rules, LocalDate day, OffsetDateTime now, List<Event> events) {
        return new Checker(cfg, day, now).check(rules, events);
    }

    private Report check(List<Rule> rules, List<Event> events) {
        // Ignore anything after `now`, so a past moment can be replayed.
        List<Event> seen = events == null ? List.of() : events.stream().filter(e -> !e.t().isAfter(now.toInstant())).toList();
        Report rep = new Report();
        rep.day = day.toString();
        rep.now = DateTimeFormatter.ISO_OFFSET_DATE_TIME.format(now);
        rep.elasticOk = events != null;

        Set<Key> known = rules.stream().map(r -> new Key(r.source, r.type)).collect(Collectors.toSet());
        Map<Key, List<List<Event>>> byType = new LinkedHashMap<>();
        for (List<Event> es : journeys(seen).values()) {
            Event pull = firstOf(es, "pull");
            if (pull == null) {
                continue;
            }
            Key key = new Key(pull.source(), fileType(pull.file()));
            if (known.contains(key)) {
                byType.computeIfAbsent(key, k -> new ArrayList<>()).add(es);
            } else {
                rep.unexpected.add(pull.file());
            }
        }
        rep.unexpected.sort(null);

        for (Rule r : rules) {
            List<List<Event>> found = byType.getOrDefault(new Key(r.source, r.type), List.of());
            found.forEach(es -> rep.files.add(checkFile(r, es)));
            if (r.ready && r.days.contains(PatternLearner.weekday(day))) {
                for (int i = found.size(); i < r.filesPerDay; i++) {
                    rep.files.add(absent(r, events != null));
                }
            }
        }
        noEvents(rep.files, seen);
        for (TrackedFile f : rep.files) {
            List<TrackedFile> same = rep.files.stream().filter(x -> x != f && x.source.equals(f.source)).toList();
            if ("never_arrived".equals(f.cause) && !same.isEmpty()) {
                String ok = same.stream().filter(x -> Set.of("ok", "late").contains(x.stages.get("pull").state))
                        .limit(3).map(x -> x.file).collect(Collectors.joining(", "));
                f.evidence.add(ok.isEmpty() ? "No other file from " + f.source + " has arrived today either"
                        : "Other files from " + f.source + " did arrive today: " + ok);
            }
        }
        rep.problems = group(rep.files);
        return rep;
    }

    private TrackedFile blank(Rule r) {
        LocalDate on = day.minusDays(r.dateShift);
        TrackedFile f = new TrackedFile();
        f.file = r.type.replace("{date}", on.format(DateTimeFormatter.BASIC_ISO_DATE)).replace("{date-}", on.toString()).replace("{seq}", "#");
        f.source = r.source;
        f.owner = owners.getOrDefault(r.source, r.source + " team");
        f.destination = r.destination;
        f.type = r.type;
        f.usual = r.usualArrival;
        f.expectedBy = r.expectedBy;
        f.learning = !r.ready;
        STAGES.forEach(s -> f.stages.put(s, new StageState("pending", null)));
        return f;
    }

    private static TrackedFile end(TrackedFile f, String status, String stage, String cause, String evidence) {
        f.status = status;
        f.stage = stage;
        f.cause = cause;
        f.evidence.add(evidence);
        f.stages.get(stage).state = status;
        return f;
    }

    private Instant deadline(Rule r) {
        return day.atTime(LocalTime.parse(r.alertAfter)).toInstant(now.getOffset());
    }

    private String local(Instant t) {
        return t.atOffset(now.getOffset()).format(HHMM);
    }

    private boolean before(Instant limit) {
        return !now.toInstant().isAfter(limit);
    }

    private TrackedFile absent(Rule r, boolean elasticOk) {
        TrackedFile f = blank(r);
        if (!elasticOk) {
            return end(f, "unknown", "pull", "elastic_unreadable", "Elastic could not be read");
        }
        if (before(deadline(r))) {
            return f;
        }
        f.overdueSince = deadline(r);
        return end(f, "missing", "pull", "never_arrived", "No event for this file today. It usually comes at %s and is almost always here by %s"
                .formatted(r.usualArrival, r.expectedBy));
    }

    /** If nothing at all has come in since several sources became overdue, the events are the problem, not the files. */
    private void noEvents(List<TrackedFile> files, List<Event> seen) {
        Instant last = seen.stream().map(Event::t).max(Comparator.naturalOrder()).orElse(null);
        List<TrackedFile> quiet = files.stream().filter(f -> f.overdueSince != null && (last == null || f.overdueSince.isAfter(last))).toList();
        if (quiet.size() >= GROUP_SIZE && distinct(quiet, f -> f.source) > 1) {
            for (TrackedFile f : quiet) {
                f.evidence.clear();
                end(f, "unknown", "pull", "no_events", "No events from any source have reached Elastic since "
                        + (last == null ? "the start of the day" : local(last)));
            }
        }
    }

    /** The first slow stage, if there is one. */
    private record Slow(String stage, String cause) {
        TrackedFile mark(TrackedFile f) {
            f.status = "late";
            f.stage = stage;
            f.cause = cause;
            return f;
        }
    }

    private TrackedFile checkFile(Rule r, List<Event> es) {
        TrackedFile f = blank(r);
        List<Event> pulls = es.stream().filter(e -> "pull".equals(e.stage())).toList();
        f.uuid = pulls.getFirst().uuid();
        f.file = pulls.getFirst().file();
        Instant deadline = deadline(r);
        Slow late = null;

        // 1. PULL (any success wins, so a retry that worked is not a problem)
        Event ok = firstOk(es, "pull");
        if (ok == null) {
            if (before(deadline) && !f.learning) {
                return f; // a retry may still work
            }
            Event last = pulls.getLast();
            String cause = errorCause(last.message(), "pull_error");
            return end(f, cause.equals("source_not_ready") ? "missing" : "failed", "pull", cause,
                    "%d failed tries, last at %s: %s".formatted(pulls.size(), local(last.t()), last.message()));
        }
        Instant t = ok.t();
        f.stages.put("pull", new StageState("ok", local(t)));
        LocalDate named = nameDate(ok.file());
        if (named != null && ChronoUnit.DAYS.between(named, day) != r.dateShift && !f.learning) {
            return end(f, "missing", "pull", "wrong_date", "The file that came at %s has the date %s in its name".formatted(local(t), named));
        }
        if (ok.bytes() != null && ok.bytes() == 0) {
            return end(f, "failed", "pull", "empty", "Arrived at %s with 0 bytes. Its usual size is %d KB".formatted(local(t), r.usualKb));
        }
        if (ok.bytes() != null && ok.bytes() < r.minKb * 1024 && !f.learning) {
            return end(f, "failed", "pull", "too_small", "Size is %d KB. Its usual size is %d KB".formatted((long) Math.rint(ok.bytes() / 1024.0), r.usualKb));
        }
        if (t.isAfter(deadline) && !f.learning) {
            late = new Slow("pull", "arrived_late");
            f.stages.get("pull").state = "late";
            f.evidence.add("Arrived at %s. It usually comes at %s and is almost always here by %s".formatted(local(t), r.usualArrival, r.expectedBy));
        }

        // 2 and 3. PROCESS, then DELIVER
        Long size = null;
        for (String stage : List.of("process", "deliver")) {
            boolean deliver = stage.equals("deliver");
            String word = deliver ? "Delivery" : "Processing";
            List<Event> mine = es.stream().filter(e -> stage.equals(e.stage())).toList();
            ok = firstOk(es, stage);
            Instant limit = t.plus(Duration.ofMinutes(r.maxMin(stage)));
            if (ok == null) {
                Event last = mine.isEmpty() ? null : mine.getLast();
                boolean error = last != null && "error".equals(last.event());
                // Still in time, and the delivery service tries again after an error. If an earlier stage was late, keep saying so.
                if (before(limit) && (!error || deliver)) {
                    return late == null ? f : late.mark(f);
                }
                if (error) {
                    return end(f, "failed", stage, deliver ? errorCause(last.message(), "deliver_error") : "process_error",
                            "%s error at %s: %s".formatted(word, local(last.t()), last.message()));
                }
                String usual = "This step usually takes " + r.usualMin(stage) + " min";
                if (last != null) {
                    return end(f, "failed", stage, stage + "_stuck", "%s started at %s and has not finished. %s".formatted(word, local(mine.getFirst().t()), usual));
                }
                return end(f, "failed", stage, stage + "_not_started", "Ready since %s, but %s has not started. %s".formatted(local(t), word.toLowerCase(), usual));
            }
            if (deliver && ok.bytes() != null && size != null && !ok.bytes().equals(size)) {
                return end(f, "failed", stage, "size_mismatch", "Sent %d of %d bytes".formatted(ok.bytes(), size));
            }
            double took = Duration.between(t, ok.t()).toMillis() / 1000.0 / 60;
            t = ok.t();
            size = ok.bytes();
            f.stages.put(stage, new StageState("ok", local(t)));
            if (!deliver) {
                f.deliveredAs = ok.file();
            }
            if (t.isAfter(limit) && late == null) {
                late = new Slow(stage, stage + "_slow");
                f.stages.get(stage).state = "late";
                f.evidence.add("%s took %d min. It usually takes %d min".formatted(word, (long) Math.rint(took), r.usualMin(stage)));
            }
        }
        if (late != null) {
            late.mark(f).evidence.add("The file has now reached the destination");
        } else {
            f.status = "on_time";
        }
        return f;
    }

    private static <T> long distinct(Collection<TrackedFile> files, Function<TrackedFile, T> key) {
        return files.stream().map(key).distinct().count();
    }

    /** Turns files into problems. Many files with the same fault are shown once, with one common cause. */
    private static List<Problem> group(List<TrackedFile> files) {
        List<TrackedFile> bad = files.stream().filter(f -> PROBLEMS.contains(f.status)).toList();
        List<Problem> problems = new ArrayList<>();
        Set<TrackedFile> taken = new HashSet<>(); // by identity

        // A whole service stopped: files from several sources wait at the same step.
        Map<String, List<TrackedFile>> across = new LinkedHashMap<>();
        for (TrackedFile f : bad) {
            String cause = SERVICE_CAUSES.getOrDefault(f.cause, f.status.equals("unknown") ? f.cause : null);
            if (cause != null) {
                across.computeIfAbsent(cause, k -> new ArrayList<>()).add(f);
            }
        }
        across.forEach((cause, fs) -> {
            if (fs.size() >= GROUP_SIZE && distinct(fs, f -> f.source) > 1) {
                problems.add(problem(files, fs, cause, "service"));
                taken.addAll(fs);
            }
        });

        // One source has the same problem with several files.
        Map<List<String>, List<TrackedFile>> one = new LinkedHashMap<>();
        bad.stream().filter(f -> !taken.contains(f))
                .forEach(f -> one.computeIfAbsent(List.of(f.source, f.stage, f.cause), k -> new ArrayList<>()).add(f));
        for (List<TrackedFile> fs : one.values()) {
            String cause = fs.getFirst().cause;
            if (fs.size() >= GROUP_SIZE) {
                problems.add(problem(files, fs, cause, "source"));
            } else {
                fs.forEach(f -> problems.add(problem(files, List.of(f), cause, "source")));
            }
        }
        problems.sort(Comparator.comparingInt((Problem p) -> -p.files.size()).thenComparingInt(p -> PROBLEMS.indexOf(p.status)));
        return problems;
    }

    private static Problem problem(List<TrackedFile> files, List<TrackedFile> members, String cause, String scope) {
        TrackedFile first = members.getFirst();
        boolean many = members.size() > 1;
        List<String> sources = members.stream().map(f -> f.source).distinct().toList();
        List<String> evidence = new ArrayList<>();
        if (!many) {
            evidence.addAll(first.evidence);
        } else {
            if (scope.equals("source")) {
                long total = files.stream().filter(f -> f.source.equals(first.source)).count();
                evidence.add(members.size() + " of " + total + " files from " + first.source + " have the same problem");
                Set<String> works = files.stream().filter(f -> !f.source.equals(first.source) && f.stages.get(first.stage).state.equals("ok"))
                        .map(f -> f.source).collect(Collectors.toSet());
                String fine = files.stream().map(f -> f.source).distinct().filter(works::contains).collect(Collectors.joining(", "));
                if (!fine.isEmpty()) {
                    evidence.add("The same step worked today for " + fine);
                }
            } else {
                evidence.add(members.size() + " files from " + sources.size() + " different sources stopped at the same step");
            }
            evidence.add("Example, " + first.file + ": " + first.evidence.getFirst());
        }
        Problem p = new Problem();
        p.id = many ? scope + ":" + sources.getFirst() + ":" + cause : first.type;
        p.scope = many ? scope : "file";
        p.status = first.status;
        p.stage = first.stage;
        p.cause = cause;
        p.source = sources.size() == 1 ? sources.getFirst() : "Several sources";
        p.sources = sources;
        p.owner = distinct(members, f -> f.owner) == 1 ? first.owner : "the source teams";
        p.destination = distinct(members, f -> Objects.toString(f.destination)) == 1 ? first.destination : "several destinations";
        p.files = members.stream().map(f -> f.file).toList();
        p.evidence = evidence;
        return p;
    }
}
