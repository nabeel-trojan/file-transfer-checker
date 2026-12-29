package filetracker.demo;

import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.LocalTime;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.UUID;
import java.util.stream.Collectors;

/**
 * DEMO ONLY. Makes the events that the puller, processor and delivery services would send. All data is fake.
 * The real behaviour of each file is written here. The tracker never reads this class: it has to learn it from the events.
 */
public final class FakeEvents {
    static final int NEW_FILE_DAYS = 6; // LOYALTY is a new file, so the tracker should say "still learning"
    private static final Set<Integer> EVERY_DAY = Set.of(0, 1, 2, 3, 4, 5, 6), WEEKDAYS = Set.of(0, 1, 2, 3, 4);
    private static final LocalTime PROCESSOR_STOPS = LocalTime.of(7, 30);
    private static final DateTimeFormatter UTC = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'").withZone(ZoneOffset.UTC);

    /** spread, process and deliver are in minutes. shift is how many days before the arrival the date in the name is. */
    public record Flow(String id, String source, String destination, String name, String out, String arrives,
                       double spread, int kb, double process, double deliver, Set<Integer> days, int shift) {
    }

    public record Case(String id, String label, String about, Map<String, String> faults) {
    }

    /** One event with its time. doc is what is saved in Elastic. */
    public record Fake(Instant t, String uuid, Map<String, Object> doc) {
    }

    public static final List<Flow> FLOWS = List.of(
            new Flow("sales_1", "Store sales", "Data warehouse", "SALES_{date}_01.csv", "SALES_{date}_01.csv", "05:15", 6, 5200, 12, 4, EVERY_DAY, 0),
            new Flow("sales_2", "Store sales", "Data warehouse", "SALES_{date}_02.csv", "SALES_{date}_02.csv", "05:20", 6, 4800, 12, 4, EVERY_DAY, 0),
            new Flow("payroll", "Payroll", "Bank gateway", "PAY_{date}.csv", "PAYROLL_{date}.xml", "05:50", 4, 900, 5, 2, WEEKDAYS, 0),
            new Flow("payroll_adj", "Payroll", "Bank gateway", "PAYADJ_{date}.csv", "PAYADJ_{date}.xml", "06:20", 4, 60, 2, 2, WEEKDAYS, 0),
            new Flow("bank_stmt", "Bank", "Finance ledger", "STMT_{date}.txt", "STMT_{date}.txt", "06:50", 3, 340, 3, 2, EVERY_DAY, 1),
            new Flow("fx_rates", "Bank", "Finance ledger", "FXRATES_{date}.csv", "FXRATES_{date}.csv", "07:45", 2, 24, 1, 1, EVERY_DAY, 0),
            new Flow("stock", "Warehouse", "Web shop", "STOCK_{date}.csv", "STOCK_{date}.csv", "07:20", 5, 1500, 6, 3, EVERY_DAY, 0),
            new Flow("picks", "Warehouse", "Delivery planning", "PICKS_{date}.csv", "PICKS_{date}.csv", "07:25", 5, 700, 4, 2, EVERY_DAY, 0),
            new Flow("shipments", "Warehouse", "Customer portal", "SHIP_{date}.csv", "SHIPMENTS_{date}.json", "07:30", 5, 420, 4, 2, EVERY_DAY, 0),
            new Flow("returns", "Warehouse", "Refunds", "RETURNS_{date}.csv", "RETURNS_{date}.csv", "07:35", 5, 110, 3, 2, EVERY_DAY, 0),
            new Flow("pallets", "Warehouse", "Delivery planning", "PALLETS_{date}.csv", "PALLETS_{date}.csv", "07:40", 5, 260, 3, 2, EVERY_DAY, 0),
            new Flow("orders", "Web orders", "Warehouse system", "ORDERS_{date}.json", "ORDERS_{date}.csv", "08:20", 4, 800, 4, 2, EVERY_DAY, 0),
            new Flow("customers", "Web orders", "Warehouse system", "CUSTOMERS_{date}.json", "CUSTOMERS_{date}.csv", "08:40", 4, 300, 3, 2, EVERY_DAY, 0),
            new Flow("prices", "Suppliers", "Purchasing", "PRICES_{date}.xlsx", "PRICES_{date}.csv", "09:15", 9, 650, 6, 2, WEEKDAYS, 0),
            new Flow("loyalty", "Web orders", "Data warehouse", "LOYALTY_{date}.csv", "LOYALTY_{date}.csv", "10:00", 5, 90, 2, 1, EVERY_DAY, 0),
            new Flow("invoices", "Suppliers", "Accounts payable", "INVOICES_{date}.zip", "INVOICES_{date}.csv", "13:40", 8, 2400, 9, 3, WEEKDAYS, 0));

    public static final List<Case> CASES = List.of(
            new Case("normal", "Normal day", "Everything works. One failed try is repaired by a retry, so there is no false alarm.", Map.of("payroll_adj", "deliver_retry")),
            new Case("easy", "Easy: missing file", "The bank statement never arrives.", Map.of("bank_stmt", "missing")),
            new Case("medium", "Medium: late and empty", "One file is late and another has 0 bytes.", Map.of("orders", "late", "payroll", "empty")),
            new Case("hard", "Hard: one source fails", "Every Warehouse file fails with the same login error.",
                    FLOWS.stream().filter(f -> f.source().equals("Warehouse")).collect(Collectors.toMap(Flow::id, f -> "login"))),
            new Case("stuck", "Stuck: processor stops", "The processor stops at 07:30. Files are pulled but go no further.", Map.of()));

    private FakeEvents() {
    }

    static Case findCase(String id) {
        return CASES.stream().filter(c -> c.id().equals(id)).findFirst().orElseThrow(() -> new IllegalArgumentException("Unknown case"));
    }

    /** The same words always give the same random numbers. */
    private static Random random(String words) {
        UUID mixed = UUID.nameUUIDFromBytes(words.getBytes(StandardCharsets.UTF_8));
        return new Random(mixed.getMostSignificantBits() ^ mixed.getLeastSignificantBits());
    }

    private static double near(Random rnd, double mid, double dev) {
        return mid + dev * Math.clamp(rnd.nextGaussian(), -2.2, 2.2);
    }

    private static Duration minutes(double m) {
        return Duration.ofMillis(Math.round(m * 60_000));
    }

    public static List<Fake> makeCase(String id, LocalDate day, ZoneOffset zone) {
        return makeDay(day, findCase(id).faults(), zone, 0, id.equals("stuck") ? PROCESSOR_STOPS : null);
    }

    /** Past events with small natural differences, and a few bad days as in real life. */
    public static List<Fake> makeHistory(LocalDate end, int days, ZoneOffset zone, int seed) {
        Random rnd = random(seed + "" + end);
        List<String> bad = List.of("late", "login", "empty", "missing", "process_error", "deliver_error");
        List<Fake> out = new ArrayList<>();
        for (int n = days; n > 0; n--) {
            Map<String, String> faults = new LinkedHashMap<>();
            for (Flow f : FLOWS) {
                if (rnd.nextDouble() < .05) {
                    faults.put(f.id(), bad.get(rnd.nextInt(bad.size())));
                }
            }
            if (n > NEW_FILE_DAYS) {
                faults.put("loyalty", "missing");
            }
            out.addAll(makeDay(end.minusDays(n), faults, zone, seed, null));
        }
        return out;
    }

    /** All events of one day, in time order, as they would be saved in Elastic. */
    public static List<Fake> makeDay(LocalDate day, Map<String, String> faults, ZoneOffset zone, int seed, LocalTime processorStops) {
        Instant stop = processorStops == null ? Instant.MAX : day.atTime(processorStops).toInstant(zone);
        List<Fake> out = new ArrayList<>();
        for (Flow f : FLOWS) {
            if (f.days().contains(day.getDayOfWeek().getValue() - 1)) {
                new Journey(f, faults.getOrDefault(f.id(), "ok"), day, random(day + f.id() + seed), out).run(zone, stop);
            }
        }
        out.sort(Comparator.comparing(Fake::t));
        return out;
    }

    /** One file on its way through the three services. */
    private static final class Journey {
        private final Flow f;
        private final String fault, uuid, name, outName;
        private final Random rnd;
        private final List<Fake> out;
        private final LocalDate day;

        Journey(Flow f, String fault, LocalDate day, Random rnd, List<Fake> out) {
            this.f = f;
            this.fault = fault;
            this.day = day;
            this.rnd = rnd;
            this.out = out;
            byte[] id = new byte[16];
            rnd.nextBytes(id);
            uuid = UUID.nameUUIDFromBytes(id).toString();
            String on = day.minusDays(f.shift() + (fault.equals("wrong_date") ? 1 : 0)).format(DateTimeFormatter.BASIC_ISO_DATE);
            name = f.name().replace("{date}", on);
            outName = f.out().replace("{date}", on);
        }

        private void send(Instant when, String stage, String event, String file, String message, Long bytes) {
            Map<String, Object> doc = new LinkedHashMap<>();
            doc.put("@timestamp", UTC.format(when));
            doc.put("uuid", uuid);
            doc.put("service", stage + "-service");
            doc.put("source", f.source());
            doc.put("destination", f.destination());
            doc.put("file", file);
            doc.put("stage", stage);
            doc.put("event", event);
            doc.put("message", message);
            doc.put("bytes", bytes);
            doc.put("demo", true);
            out.add(new Fake(when, uuid, doc));
        }

        void run(ZoneOffset zone, Instant stop) {
            long size = (long) (near(rnd, f.kb(), f.kb() * .08) * 1024);
            Instant t = day.atTime(LocalTime.parse(f.arrives())).toInstant(zone).plus(minutes(near(rnd, 0, f.spread() / 2)));
            Duration work = minutes(Math.max(.4, near(rnd, f.process(), f.process() * .15)));
            Duration carry = minutes(Math.max(.4, near(rnd, f.deliver(), f.deliver() * .15)));

            // 1. Pull
            String error = switch (fault) {
                case "login" -> "SFTP login failed: Permission denied (publickey)";
                case "network" -> "SFTP connect timed out after 30s";
                case "not_ready" -> "No such file on source: " + name;
                default -> null;
            };
            if (fault.equals("missing")) {
                return;
            }
            if (error != null) {
                for (int i = 0; i < 3; i++) {
                    send(t.plus(minutes(5 * i)), "pull", "error", name, error, null);
                }
                return;
            }
            if (fault.equals("retry_ok")) {
                send(t.minus(minutes(3)), "pull", "error", name, "Connection reset by peer", null);
            }
            if (fault.equals("late")) {
                t = t.plus(minutes(55));
            }
            if (fault.equals("empty")) {
                size = 0;
            } else if (fault.equals("small")) {
                size /= 8;
            }
            send(t, "pull", "success", name, "Copied from SFTP to S3", size);
            if (Set.of("empty", "small", "process_never").contains(fault)) {
                return;
            }

            // 2. Process
            t = t.plusSeconds(5);
            if (!t.isBefore(stop)) {
                return;
            }
            send(t, "process", "start", name, "Processing started", null);
            t = t.plus(work).plus(minutes(fault.equals("process_slow") ? 45 : 0));
            if (fault.equals("process_stuck") || !t.isBefore(stop)) {
                return;
            }
            if (fault.equals("process_error")) {
                send(t, "process", "error", name, "Row 4182: expected 12 columns, found 11", null);
                return;
            }
            long outSize = (long) (size * (.6 + .3 * rnd.nextDouble()));
            send(t, "process", "success", outName, "Processed file saved to S3", outSize);

            // 3. Deliver
            if (fault.equals("deliver_never")) {
                return;
            }
            if (fault.equals("deliver_error")) {
                for (int i = 0; i < 3; i++) {
                    send(t.plus(carry).plus(minutes(2 * i)), "deliver", "error", outName, "SFTP connection refused by destination", null);
                }
                return;
            }
            if (fault.equals("deliver_retry")) {
                send(t.plus(carry), "deliver", "error", outName, "Connection reset by peer", null);
                t = t.plus(minutes(1));
            }
            t = t.plus(carry).plus(minutes(fault.equals("deliver_slow") ? 40 : 0));
            send(t, "deliver", "success", outName, "Copied from S3 to destination SFTP", fault.equals("deliver_partial") ? outSize / 2 : outSize);
        }
    }
}
