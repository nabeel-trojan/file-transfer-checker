package filetracker.tracker;

import java.time.DateTimeException;
import java.time.Duration;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.IntStream;

/**
 * Learns what is normal for each file type from past events in Elastic. Plain statistics, no AI.
 * For each type: the days it comes, files per day, arrival time, size, and time per stage.
 * Times and sizes come only from files that reached their destination, without outliers, so a bad day does not become normal.
 */
public final class PatternLearner {
    static final int MIN_DAYS = 12;   // days needed before we raise "missing" or "late" for a type
    static final int MARGIN_MIN = 10; // extra minutes after the time by which 95% of files had arrived
    private static final Pattern DATE = Pattern.compile("(?<!\\d)(20\\d{2})(-?)(0[1-9]|1[0-2])\\2(0[1-9]|[12]\\d|3[01])(?!\\d)");
    private static final Pattern COUNTER = Pattern.compile("(?<![A-Za-z\\d])\\d{4,}(?!\\d)");

    record Key(String source, String type) {
    }

    private record Row(LocalDate day, double arrival, long size, long shift, double process, double deliver, String destination) {
    }

    private record Usual(double middle, double by) {
    }

    private PatternLearner() {
    }

    /** PAY_20261229.csv becomes PAY_{date}.csv. Long counters become {seq}; short part numbers such as _01 stay. */
    public static String fileType(String name) {
        name = DATE.matcher(name).replaceAll(m -> m.group(2).isEmpty() ? "{date}" : "{date-}");
        return COUNTER.matcher(name).replaceAll("{seq}");
    }

    static LocalDate nameDate(String name) {
        Matcher m = DATE.matcher(name);
        try {
            return m.find() ? LocalDate.of(Integer.parseInt(m.group(1)), Integer.parseInt(m.group(3)), Integer.parseInt(m.group(4))) : null;
        } catch (DateTimeException e) {
            return null;
        }
    }

    /** Groups events by UUID, so a file is followed even when its name changes on the way. */
    static Map<String, List<Event>> journeys(List<Event> events) {
        Map<String, List<Event>> out = new LinkedHashMap<>();
        for (Event e : events) {
            if (e.uuid() != null && !e.uuid().isEmpty()) {
                out.computeIfAbsent(e.uuid(), k -> new ArrayList<>()).add(e);
            }
        }
        out.values().forEach(es -> es.sort(Comparator.comparing(Event::t)));
        return out;
    }

    static Event firstOf(List<Event> events, String stage) {
        return events.stream().filter(e -> stage.equals(e.stage())).findFirst().orElse(null);
    }

    static Event firstOk(List<Event> events, String stage) {
        return events.stream().filter(e -> stage.equals(e.stage()) && "success".equals(e.event())).findFirst().orElse(null);
    }

    static double median(Collection<? extends Number> values) {
        double[] s = values.stream().mapToDouble(Number::doubleValue).sorted().toArray();
        int n = s.length;
        return n % 2 == 1 ? s[n / 2] : (s[n / 2 - 1] + s[n / 2]) / 2;
    }

    /** The middle, and the value that covers 95%, after dropping outliers. */
    private static Usual usual(List<Double> values, double smallest) {
        double mid = median(values);
        double spread = 1.4826 * median(values.stream().map(v -> Math.abs(v - mid)).toList());
        List<Double> good = values.stream().filter(v -> Math.abs(v - mid) <= Math.max(4 * spread, smallest)).sorted().toList();
        return new Usual(mid, good.get((int) Math.ceil(.95 * good.size()) - 1));
    }

    private static String hhmm(double minutes) {
        int m = Math.min((int) minutes, 1439);
        return "%02d:%02d".formatted(m / 60, m % 60);
    }

    static int weekday(LocalDate d) {
        return d.getDayOfWeek().getValue() - 1;
    }

    private static double minutesBetween(Event from, Event to) {
        return Duration.between(from.t(), to.t()).toMillis() / 1000.0 / 60;
    }

    public static List<Rule> learn(List<Event> events, ZoneOffset zone, Map<String, TrackerConfig.Correction> overrides) {
        Map<Key, List<Row>> groups = new LinkedHashMap<>();
        Map<Key, TreeSet<LocalDate>> came = new LinkedHashMap<>();
        Set<LocalDate> allDays = new TreeSet<>();
        for (List<Event> es : journeys(events).values()) {
            Event tried = firstOf(es, "pull");
            if (tried != null) { // a failed transfer still shows that the file was planned for that day
                LocalDate day = tried.t().atOffset(zone).toLocalDate();
                came.computeIfAbsent(new Key(tried.source(), fileType(tried.file())), k -> new TreeSet<>()).add(day);
                allDays.add(day);
            }
            Event pull = firstOk(es, "pull"), proc = firstOk(es, "process"), deliv = firstOk(es, "deliver");
            if (pull != null && proc != null && deliv != null) {
                OffsetDateTime t = pull.t().atOffset(zone);
                LocalDate named = nameDate(pull.file());
                groups.computeIfAbsent(new Key(pull.source(), fileType(pull.file())), k -> new ArrayList<>()).add(new Row(
                        t.toLocalDate(), t.getHour() * 60 + t.getMinute() + t.getSecond() / 60.0, pull.bytes() == null ? 0 : pull.bytes(),
                        named == null ? 0 : ChronoUnit.DAYS.between(named, t.toLocalDate()),
                        minutesBetween(pull, proc), minutesBetween(proc, deliv), deliv.destination()));
            }
        }
        List<Rule> rules = new ArrayList<>();
        groups.forEach((key, rows) -> {
            Rule r = rule(key, rows, came.get(key), allDays);
            TrackerConfig.Correction c = overrides.get(key.type());
            if (c != null) {
                r.correct(c);
            }
            rules.add(r);
        });
        rules.sort(Comparator.comparing((Rule r) -> r.usualArrival).thenComparing(r -> r.type));
        return rules;
    }

    private static Rule rule(Key key, List<Row> rows, TreeSet<LocalDate> seen, Set<LocalDate> allDays) {
        Set<LocalDate> healthy = new TreeSet<>(rows.stream().map(Row::day).toList());
        List<LocalDate> since = allDays.stream().filter(d -> !d.isBefore(seen.first())).toList();
        Usual arrival = usual(rows.stream().map(Row::arrival).toList(), 15);
        Usual process = usual(rows.stream().map(Row::process).toList(), 5);
        Usual deliver = usual(rows.stream().map(Row::deliver).toList(), 5);
        List<Long> sizes = new ArrayList<>(rows.stream().map(Row::size).toList());
        Collections.sort(sizes);

        Rule r = new Rule();
        r.type = key.type();
        r.source = key.source();
        r.destination = rows.getLast().destination();
        // A weekday counts if the file came on at least 60% of those weekdays since it first appeared.
        r.days = IntStream.range(0, 7).filter(w -> {
            long possible = since.stream().filter(d -> weekday(d) == w).count();
            return possible > 0 && (double) seen.stream().filter(d -> weekday(d) == w).count() / possible >= .6;
        }).boxed().toList();
        r.filesPerDay = (int) Math.rint(median(healthy.stream().map(d -> rows.stream().filter(x -> x.day().equals(d)).count()).toList()));
        r.dateShift = (int) Math.rint(median(rows.stream().map(Row::shift).toList()));
        r.usualArrival = hhmm(arrival.middle());
        r.expectedBy = hhmm(Math.ceil(arrival.by()));
        r.alertAfter = hhmm(Math.ceil(arrival.by()) + MARGIN_MIN);
        r.usualKb = (long) Math.rint(median(sizes) / 1024);
        r.minKb = Math.max(1, (long) Math.rint(sizes.get((int) (.05 * sizes.size())) / 1024.0 / 2));
        r.processUsualMin = (int) Math.rint(process.middle());
        r.processMaxMin = (int) Math.ceil(process.by() + Math.max(5, process.by()));
        r.deliverUsualMin = (int) Math.rint(deliver.middle());
        r.deliverMaxMin = (int) Math.ceil(deliver.by() + Math.max(5, deliver.by()));
        r.daysSeen = healthy.size();
        r.ready = healthy.size() >= MIN_DAYS && !r.days.isEmpty();
        return r;
    }
}
