package filetracker.tracker;

import io.smallrye.config.ConfigMapping;
import io.smallrye.config.WithDefault;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Map;
import java.util.Optional;

/** Everything a person can set. The values are in application.properties. */
@ConfigMapping(prefix = "tracker")
public interface TrackerConfig {
    int utcOffsetHours();
    int checkEverySec();
    int historyDays();
    Optional<String> webhookUrl();
    String aiCacheFile();
    @WithDefault("true") boolean autostart();
    Elastic elastic();
    Ollama ollama();
    Map<String, String> owners();
    Map<String, Correction> overrides();

    default ZoneOffset zone() {
        return ZoneOffset.ofHours(utcOffsetHours());
    }

    interface Elastic {
        String url();
        String index();
        Optional<String> caFile();
        int pageSize();
        /** Our field name to the name used in Elastic. */
        Map<String, String> fields();
        Map<String, String> stageValues();
        Map<String, String> eventValues();
    }

    interface Ollama {
        String url();
        String model();
        int numCtx();
        int timeoutSec();
    }

    /** Learned values that a person corrected, per file type. */
    interface Correction {
        Optional<List<Integer>> days();
        Optional<Integer> filesPerDay();
        Optional<Integer> dateShift();
        Optional<String> usualArrival();
        Optional<String> expectedBy();
        Optional<String> alertAfter();
        Optional<Long> usualKb();
        Optional<Long> minKb();
        Optional<Integer> processUsualMin();
        Optional<Integer> processMaxMin();
        Optional<Integer> deliverUsualMin();
        Optional<Integer> deliverMaxMin();
    }
}
