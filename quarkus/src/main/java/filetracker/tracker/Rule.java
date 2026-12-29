package filetracker.tracker;

import com.fasterxml.jackson.databind.PropertyNamingStrategies;
import com.fasterxml.jackson.databind.annotation.JsonNaming;
import java.util.List;

/** What is normal for one file type. */
@JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
public class Rule {
    public String type;
    public String source;
    public String destination;
    public List<Integer> days; // 0 is Monday
    public int filesPerDay;
    public int dateShift;
    public String usualArrival;
    public String expectedBy;
    public String alertAfter;
    public long usualKb;
    public long minKb;
    public int processUsualMin;
    public int processMaxMin;
    public int deliverUsualMin;
    public int deliverMaxMin;
    public int daysSeen;
    public boolean ready;
    public boolean corrected;

    int maxMin(String stage) {
        return stage.equals("process") ? processMaxMin : deliverMaxMin;
    }

    int usualMin(String stage) {
        return stage.equals("process") ? processUsualMin : deliverUsualMin;
    }

    void correct(TrackerConfig.Correction c) {
        c.days().ifPresent(v -> days = v);
        c.filesPerDay().ifPresent(v -> filesPerDay = v);
        c.dateShift().ifPresent(v -> dateShift = v);
        c.usualArrival().ifPresent(v -> usualArrival = v);
        c.expectedBy().ifPresent(v -> expectedBy = v);
        c.alertAfter().ifPresent(v -> alertAfter = v);
        c.usualKb().ifPresent(v -> usualKb = v);
        c.minKb().ifPresent(v -> minKb = v);
        c.processUsualMin().ifPresent(v -> processUsualMin = v);
        c.processMaxMin().ifPresent(v -> processMaxMin = v);
        c.deliverUsualMin().ifPresent(v -> deliverUsualMin = v);
        c.deliverMaxMin().ifPresent(v -> deliverMaxMin = v);
        corrected = ready = true;
    }
}
