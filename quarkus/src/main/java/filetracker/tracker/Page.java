package filetracker.tracker;

import filetracker.tracker.Report.Problem;
import filetracker.tracker.Report.StageState;
import filetracker.tracker.Report.TrackedFile;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.stream.Collectors;

/** Builds the changing parts of the simple status page (index.html). A React page can use /api/report instead. */
final class Page {
    private static final Map<String, String> LABEL = Map.of("on_time", "On time", "late", "Late", "missing", "Missing", "failed", "Failed", "waiting", "Waiting", "unknown", "Unknown");
    private static final List<String> ORDER = List.of("missing", "failed", "unknown", "late", "waiting", "on_time");
    private static final Map<String, String> STAGES = new LinkedHashMap<>();
    private static final List<String> DAYS = List.of("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun");

    static {
        STAGES.put("pull", "Pull");
        STAGES.put("process", "Process");
        STAGES.put("deliver", "Deliver");
    }

    private Page() {
    }

    /** Makes text safe to put into HTML. */
    private static String e(String s) {
        return String.valueOf(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\"", "&quot;").replace("'", "&#x27;");
    }

    static String day(Report rep, List<Monitor.Alert> alerts, boolean aiWaiting, String aiError) {
        List<TrackedFile> files = rep.files.stream().sorted(Comparator.comparingInt((TrackedFile f) -> ORDER.indexOf(f.status)).thenComparing(f -> f.usual)).toList();
        int bad = rep.problems.stream().mapToInt(p -> p.files.size()).sum();
        StringBuilder h = new StringBuilder();
        h.append("<header><div class=w><div>File transfer status, ").append(e(rep.day)).append(", checked at ").append(e(rep.clock())).append("</div><h1>")
                .append(bad > 0 ? bad + " of " + files.size() + " files need attention" : "No problems found so far").append("</h1>")
                .append("<p class=big>").append(e(rep.counts)).append("</p>");
        if (rep.summary != null) {
            h.append("<p class=big>").append(e(rep.summary)).append("</p><p class=small>Numbers counted by rules. Summary written by ").append(e(rep.summaryBy)).append("</p>");
        } else if (!rep.problems.isEmpty() && aiError != null) {
            h.append("<p class=small>The AI is not available, so standard explanations are shown.</p>");
        } else if (!rep.problems.isEmpty() && aiWaiting) {
            h.append("<p class=small>The AI is writing its explanation. Standard text is shown until then.</p>");
        }
        if (!rep.elasticOk) {
            h.append("<p class=warn>Elastic could not be read, so file statuses are unknown.</p>");
        }
        h.append("<div class=src>");
        files.stream().map(f -> f.source).distinct().sorted().forEach(s -> {
            List<TrackedFile> mine = files.stream().filter(f -> f.source.equals(s)).toList();
            long n = mine.stream().filter(f -> Checker.PROBLEMS.contains(f.status)).count();
            String text = n > 0 ? n + " of " + mine.size() + " with problems" : mine.stream().anyMatch(f -> f.status.equals("waiting")) ? "Waiting" : "All on time";
            h.append("<div class=\"").append(n > 0 ? "" : "good").append("\"><b>").append(e(s)).append("</b>").append(text).append("</div>");
        });
        h.append("</div></div></header><div class=w>");
        if (!rep.problems.isEmpty()) {
            h.append("<h2>What to fix</h2>");
        }
        rep.problems.forEach(p -> h.append(problem(p)));
        if (!alerts.isEmpty()) {
            h.append("<h2>Latest alerts</h2>");
            alerts.subList(Math.max(0, alerts.size() - 8), alerts.size()).reversed().forEach(a -> h.append("<div class=row style=\"grid-template-columns:52px 1fr\"><b>")
                    .append(e(a.time())).append("</b><div>").append(e(a.text())).append("</div></div>"));
        }
        h.append("<h2>All files</h2>");
        files.forEach(f -> h.append(file(f)));
        if (!rep.unexpected.isEmpty()) {
            h.append("<h2>Files we have not seen before</h2><p>").append(rep.unexpected.stream().map(Page::e).collect(Collectors.joining("<br>"))).append("</p>");
        }
        return h.append("</div>").toString();
    }

    private static String problem(Problem p) {
        boolean many = p.files.size() > 1;
        String listed = many ? "<ul class=files>" + p.files.stream().map(x -> "<li>" + e(x) + "</li>").collect(Collectors.joining()) + "</ul>" : "";
        return "<section class=\"prob" + (many ? " group" : "") + "\"><div><span class=\"tag " + p.status + "\">" + LABEL.get(p.status) + "</span> at " + p.stage
                + "<h3>" + e(many ? p.files.size() + " files, one common cause" : p.files.getFirst()) + "</h3>" + listed
                + "<div class=dim>" + e(String.join(", ", p.sources)) + " to " + e(p.destination) + "<br>Owner: " + e(p.owner) + "</div></div>"
                + "<div><p><b>Likely reason:</b> " + e(p.reason) + "</p><p><b>Next step:</b> " + e(p.nextStep) + "</p>"
                + "<div class=dim>Evidence: " + e(String.join(". ", p.evidence)) + ".<br>"
                + e(p.explainedBy.equals("standard") ? "Standard explanation" : "Explained by " + p.explainedBy) + "</div></div></section>";
    }

    private static String file(TrackedFile f) {
        StringBuilder cells = new StringBuilder();
        STAGES.forEach((key, name) -> {
            StageState s = f.stages.get(key);
            String text = s.time == null ? "" : s.time;
            if (!s.state.equals("ok") && !s.state.equals("pending")) {
                text = (text + " " + LABEL.get(s.state).toLowerCase()).strip();
            }
            cells.append("<span class=\"").append(s.state).append("\">").append(name).append("<br>").append(text.isEmpty() ? "&ndash;" : e(text)).append("</span>");
        });
        String info = f.source + ", usually " + f.usual + ", by " + f.expectedBy + (f.learning ? " (still learning)" : "");
        String id = f.uuid == null ? "" : "<br>ID " + e(f.uuid.substring(0, Math.min(8, f.uuid.length())));
        return "<div class=row><div><b>" + e(f.file) + "</b><div class=dim>" + e(info) + id + "</div></div><div class=pipe>" + cells
                + "</div><div><span class=\"tag " + f.status + "\">" + LABEL.get(f.status) + "</span></div></div>";
    }

    private static String days(Rule r) {
        return r.days.size() == 7 ? "Every day" : r.days.equals(List.of(0, 1, 2, 3, 4)) ? "Mon to Fri"
                : r.days.isEmpty() ? "Not clear yet" : r.days.stream().map(DAYS::get).collect(Collectors.joining(", "));
    }

    static String learned(List<Rule> rules, int historyDays) {
        String rows = rules.stream().map(r -> "<tr><td><b>" + e(r.type) + "</b><br><span class=dim>" + e(r.source) + "</span></td><td>" + days(r) + "</td><td>" + e(r.usualArrival)
                + "</td><td>" + e(r.expectedBy) + "</td><td>" + e(r.alertAfter) + "</td><td>" + String.format(Locale.ROOT, "%,d", r.usualKb) + " KB</td><td>" + r.processUsualMin
                + " min</td><td>" + r.deliverUsualMin + " min</td><td>"
                + (r.corrected ? "Set by a person" : r.ready ? r.daysSeen + " days" : "Still learning (" + r.daysSeen + " days)") + "</td></tr>").collect(Collectors.joining());
        return "<h2>What the tracker learned</h2><p>Worked out from the last " + historyDays + " days of events in Elastic. Nobody typed in these times. "
                + "New file types are not reported as missing or late until there is enough history.</p><div class=scroll><table><tr><th>File</th><th>Days</th><th>Usually arrives</th><th>95% here by</th>"
                + "<th>Alert after</th><th>Usual size</th><th>Processing</th><th>Delivery</th><th>Based on</th></tr>" + rows + "</table></div>";
    }
}
