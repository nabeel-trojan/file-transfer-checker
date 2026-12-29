package filetracker.chat;

import filetracker.tracker.JsonHttp;
import jakarta.ws.rs.Consumes;
import jakarta.ws.rs.POST;
import jakarta.ws.rs.Path;
import jakarta.ws.rs.core.MediaType;
import jakarta.ws.rs.core.Response;
import jakarta.ws.rs.core.StreamingOutput;
import java.io.IOException;
import java.io.OutputStream;
import java.net.http.HttpTimeoutException;
import java.util.List;
import java.util.Map;
import org.jboss.logging.Logger;

/** Answers one chat question. The reply is one JSON object per line: {"text": ...} pieces, or {"error": ...}. */
@Path("/api/chat")
public class ChatResource {
    private static final Logger LOG = Logger.getLogger(ChatResource.class);
    private final ChatService chat;

    public record Question(List<ChatService.Message> messages) {
    }

    public ChatResource(ChatService chat) {
        this.chat = chat;
    }

    @POST
    @Consumes(MediaType.APPLICATION_JSON)
    public Response ask(Question q) {
        List<ChatService.Message> messages;
        try {
            messages = ChatService.prepare(q == null ? null : q.messages());
        } catch (IllegalArgumentException e) {
            return Response.status(400).type(MediaType.APPLICATION_JSON).entity(Map.of("error", e.getMessage())).build();
        }
        StreamingOutput body = out -> {
            boolean[] userLeft = {false};
            try {
                chat.answer(messages, piece -> {
                    try {
                        line(out, "text", piece);
                    } catch (IOException e) {
                        userLeft[0] = true;
                        throw e;
                    }
                });
            } catch (IOException e) {
                if (!userLeft[0]) {
                    LOG.warnf("Chat: %s", e);
                    line(out, "error", e instanceof HttpTimeoutException && !(e instanceof java.net.http.HttpConnectTimeoutException)
                            ? "The AI took too long to answer. Please try again." : "The AI is not available. Check that Ollama is running, then try again.");
                }
            }
        };
        return Response.ok(body).type("application/x-ndjson").header("Cache-Control", "no-store").build();
    }

    private static void line(OutputStream out, String key, String value) throws IOException {
        out.write((JsonHttp.JSON.writeValueAsString(Map.of(key, value)) + "\n").getBytes(java.nio.charset.StandardCharsets.UTF_8));
        out.flush();
    }
}
