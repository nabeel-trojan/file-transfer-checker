package filetracker.tracker;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.ws.rs.GET;
import jakarta.ws.rs.Path;
import jakarta.ws.rs.Produces;
import jakarta.ws.rs.core.MediaType;
import java.util.Map;
import org.jboss.resteasy.reactive.Cache;

@Path("/api")
@Produces(MediaType.APPLICATION_JSON)
public class TrackerResource {
    private final Monitor monitor;

    public TrackerResource(Monitor monitor) {
        this.monitor = monitor;
    }

    /** For the simple page: ready-made HTML. */
    @GET
    @Path("/page")
    @Cache(noStore = true)
    public Map<String, Object> page() {
        return monitor.page();
    }

    /** For any other user interface: files, problems, texts and learned limits as data. */
    @GET
    @Path("/report")
    @Cache(noStore = true)
    public JsonNode report() {
        return monitor.report();
    }
}
