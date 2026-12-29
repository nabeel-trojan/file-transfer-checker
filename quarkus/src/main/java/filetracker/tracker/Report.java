package filetracker.tracker;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.databind.PropertyNamingStrategies;
import com.fasterxml.jackson.databind.annotation.JsonNaming;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** The result of one check. /api/report returns it as JSON. */
@JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
public class Report {
    public String day;
    public String now;
    public boolean elasticOk;
    public List<TrackedFile> files = new ArrayList<>();
    public List<Problem> problems = new ArrayList<>();
    public List<String> unexpected = new ArrayList<>();
    // Texts, added by Explainer
    public String counts;
    public String summary;
    public String summaryBy;

    /** The time of the check as HH:mm. */
    String clock() {
        return now.substring(11, 16);
    }

    @JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
    public static class TrackedFile {
        public String file;
        public String uuid;
        public String source;
        public String owner;
        public String destination;
        public String type;
        public String usual;
        public String expectedBy;
        public boolean learning;
        public String status = "waiting";
        public String stage;
        public String cause;
        public List<String> evidence = new ArrayList<>();
        public Map<String, StageState> stages = new LinkedHashMap<>();
        @JsonInclude(JsonInclude.Include.NON_NULL)
        public String deliveredAs;
        java.time.Instant overdueSince; // only used during a check
    }

    public static class StageState {
        public String state;
        public String time;

        StageState(String state, String time) {
            this.state = state;
            this.time = time;
        }
    }

    @JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
    public static class Problem {
        public String id;
        public String scope;
        public String status;
        public String stage;
        public String cause;
        public String source;
        public List<String> sources;
        public String owner;
        public String destination;
        public List<String> files;
        public List<String> evidence;
        // Texts, added by Explainer
        public String reason;
        public String nextStep;
        public String explainedBy;
    }
}
