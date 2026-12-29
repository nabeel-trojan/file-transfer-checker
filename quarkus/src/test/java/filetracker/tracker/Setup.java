package filetracker.tracker;

import com.fasterxml.jackson.databind.JsonNode;
import filetracker.demo.FakeEvents;
import io.smallrye.config.PropertiesConfigSource;
import io.smallrye.config.SmallRyeConfigBuilder;
import java.io.IOException;
import java.time.LocalDate;
import java.time.LocalTime;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.Map;
import java.util.stream.StreamSupport;

/** Things that many tests need. */
final class Setup {
    static final LocalDate DAY = LocalDate.of(2026, 12, 29);
    static final TrackerConfig CFG = config(Map.of());

    private Setup() {
    }

    /** The real application.properties, with some values changed. */
    static TrackerConfig config(Map<String, String> changes) {
        try {
            return new SmallRyeConfigBuilder().addDiscoveredConverters().addDefaultInterceptors()
                    .withSources(new PropertiesConfigSource(Setup.class.getResource("/application.properties"), 100), new PropertiesConfigSource(changes, "changes", 200))
                    .withMapping(TrackerConfig.class).withMappingIgnore("**").build().getConfigMapping(TrackerConfig.class);
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
    }

    static OffsetDateTime at(String time) {
        return at(DAY, time);
    }

    static OffsetDateTime at(LocalDate day, String time) {
        return day.atTime(LocalTime.parse(time)).atOffset(CFG.zone());
    }

    static List<Event> read(List<FakeEvents.Fake> events) {
        return events.stream().map(e -> ElasticEvents.event(CFG.elastic(), JsonHttp.JSON.valueToTree(e.doc()))).toList();
    }

    static List<Event> read(JsonNode events) {
        return StreamSupport.stream(events.spliterator(), false).map(e -> ElasticEvents.event(CFG.elastic(), e)).toList();
    }
}
