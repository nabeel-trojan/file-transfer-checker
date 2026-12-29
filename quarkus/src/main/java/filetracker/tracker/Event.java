package filetracker.tracker;

import java.time.Instant;

/** One event from Elastic, in our own field names. stage and event are null if the value is not mapped. */
public record Event(Instant t, String uuid, String source, String destination, String file,
                    String stage, String event, String message, Long bytes) {
}
