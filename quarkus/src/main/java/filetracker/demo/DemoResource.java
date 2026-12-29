package filetracker.demo;

import jakarta.ws.rs.Consumes;
import jakarta.ws.rs.GET;
import jakarta.ws.rs.NotFoundException;
import jakarta.ws.rs.POST;
import jakarta.ws.rs.Path;
import jakarta.ws.rs.Produces;
import jakarta.ws.rs.core.MediaType;
import jakarta.ws.rs.core.Response;
import java.io.IOException;
import java.util.Map;
import org.jboss.resteasy.reactive.Cache;

/** The demo buttons. Not found unless demo.enabled=true. */
@Path("/api/demo")
@Produces(MediaType.APPLICATION_JSON)
public class DemoResource {
    private final Demo demo;

    public record Action(String action, String name, String file) {
    }

    public DemoResource(Demo demo) {
        this.demo = demo;
    }

    @GET
    @Cache(noStore = true)
    public Demo.State state() {
        if (!demo.enabled()) {
            throw new NotFoundException();
        }
        return demo.state();
    }

    /** Accepting only JSON stops other web pages from pressing the demo buttons. */
    @POST
    @Consumes(MediaType.APPLICATION_JSON)
    public Response act(Action a) {
        if (!demo.enabled()) {
            throw new NotFoundException();
        }
        try {
            switch (a == null || a.action() == null ? "" : a.action()) {
                case "load" -> demo.load(a.name());
                case "play" -> demo.play();
                case "remove" -> demo.remove(a.file());
                default -> throw new IllegalArgumentException("Unknown action");
            }
            return Response.ok(Map.of("ok", true)).build();
        } catch (IllegalArgumentException e) {
            return Response.status(400).entity(Map.of("error", e.getMessage())).build();
        } catch (IOException e) {
            return Response.status(502).entity(Map.of("error", "Elastic: " + e.getMessage())).build();
        }
    }
}
