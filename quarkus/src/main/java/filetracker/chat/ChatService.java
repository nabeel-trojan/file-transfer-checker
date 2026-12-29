package filetracker.chat;

import com.fasterxml.jackson.databind.JsonNode;
import filetracker.tracker.Explainer;
import filetracker.tracker.JsonHttp;
import filetracker.tracker.TrackerConfig;
import jakarta.enterprise.context.ApplicationScoped;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Trakkii: a general chat with the local Ollama model. It cannot see or change anything in the tracker. */
@ApplicationScoped
public class ChatService {
    static final int MAX_CHARS = 4000, MAX_HISTORY_CHARS = 8000; // so that everything fits in the model's context

    public record Message(String role, String content) {
    }

    /** Receives the answer piece by piece. */
    interface Out {
        void text(String piece) throws IOException;
    }

    private final TrackerConfig cfg;
    private final Explainer explainer;
    private final HttpClient http = HttpClient.newBuilder().proxy(HttpClient.Builder.NO_PROXY).version(HttpClient.Version.HTTP_1_1).connectTimeout(Duration.ofSeconds(5)).build();

    public ChatService(TrackerConfig cfg, Explainer explainer) {
        this.cfg = cfg;
        this.explainer = explainer;
    }

    /** Refuses a wrong conversation, and keeps only the newest messages of a long one. */
    static List<Message> prepare(List<Message> messages) {
        if (messages == null || messages.isEmpty() || messages.stream().anyMatch(m -> m == null || m.content() == null || m.content().isBlank()
                || !List.of("user", "assistant").contains(String.valueOf(m.role()))) || !messages.getLast().role().equals("user")) {
            throw new IllegalArgumentException("Please type a question.");
        }
        if (messages.getLast().content().length() > MAX_CHARS) {
            throw new IllegalArgumentException("That question is too long. Please keep it under " + MAX_CHARS + " characters.");
        }
        List<Message> out = new ArrayList<>();
        int size = 0;
        for (Message m : messages.reversed()) {
            size += m.content().length();
            if (size > MAX_HISTORY_CHARS) {
                break;
            }
            out.addFirst(m);
        }
        return out;
    }

    void answer(List<Message> messages, Out out) throws IOException {
        List<Message> all = new ArrayList<>();
        all.add(new Message("system", "You are Trakkii, a friendly chat assistant. Answer general questions clearly, in simple words, and keep answers short unless the user asks for more. "
                + "Today is " + LocalDate.now(cfg.zone()) + ". You run on this computer without internet, so say so when a question needs live or recent information, and say when you are not sure. "
                + "You cannot see the file tracker's data. For the status of a file, tell the user to look at the tracker page. Do not use tables."));
        all.addAll(messages);
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("model", cfg.ollama().model());
        body.put("stream", true);
        body.put("keep_alive", "30m");
        body.put("think", cfg.ollama().model().startsWith("gpt-oss") ? "low" : false);
        body.put("messages", all);
        // The same num_ctx as the tracker: another value would make Ollama load the model again.
        body.put("options", Map.of("temperature", 0.6, "num_ctx", cfg.ollama().numCtx(), "num_predict", 900));
        HttpRequest req = HttpRequest.newBuilder(URI.create(cfg.ollama().url().replaceAll("/+$", "") + "/api/chat")).timeout(Duration.ofSeconds(cfg.ollama().timeoutSec()))
                .header("Content-Type", "application/json").POST(HttpRequest.BodyPublishers.ofString(JsonHttp.JSON.writeValueAsString(body))).build();
        explainer.chatStarts();
        try {
            HttpResponse<InputStream> res = http.send(req, HttpResponse.BodyHandlers.ofInputStream());
            // Closing the stream also stops Ollama when the user leaves or presses Stop.
            try (BufferedReader lines = new BufferedReader(new InputStreamReader(res.body(), StandardCharsets.UTF_8))) {
                if (res.statusCode() != 200) {
                    throw new IOException("Ollama answered with HTTP " + res.statusCode());
                }
                for (String line = lines.readLine(); line != null; line = lines.readLine()) {
                    JsonNode part = JsonHttp.JSON.readTree(line);
                    if (part.has("error")) {
                        throw new IOException(part.path("error").asText());
                    }
                    String piece = part.path("message").path("content").asText();
                    if (!piece.isEmpty()) {
                        out.text(piece);
                    }
                    if (part.path("done").asBoolean()) {
                        return;
                    }
                }
                throw new IOException("The answer stopped early");
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IOException("Stopped", e);
        } finally {
            explainer.chatEnds();
        }
    }
}
