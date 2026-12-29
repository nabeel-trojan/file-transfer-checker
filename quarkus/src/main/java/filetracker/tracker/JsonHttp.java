package filetracker.tracker;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.io.InputStream;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.GeneralSecurityException;
import java.security.KeyStore;
import java.security.cert.Certificate;
import java.security.cert.CertificateFactory;
import java.time.Duration;
import java.util.Map;
import javax.net.ssl.SSLContext;
import javax.net.ssl.TrustManagerFactory;

/** Small JSON client. It talks to servers directly, even if the computer has a web proxy set. */
public final class JsonHttp {
    public static final ObjectMapper JSON = new ObjectMapper();
    private final HttpClient client;

    /** The server answered with an error code. */
    public static class StatusException extends IOException {
        public final int code;

        StatusException(int code, String message) {
            super(message);
            this.code = code;
        }
    }

    /** caFile is a PEM file with the certificate authority to trust, or null for the normal ones. */
    public JsonHttp(String caFile) {
        HttpClient.Builder b = HttpClient.newBuilder().proxy(HttpClient.Builder.NO_PROXY).version(HttpClient.Version.HTTP_1_1).connectTimeout(Duration.ofSeconds(5));
        if (caFile != null) {
            b.sslContext(trusting(caFile));
        }
        client = b.build();
    }

    private static SSLContext trusting(String caFile) {
        try (InputStream in = Files.newInputStream(Path.of(caFile))) {
            KeyStore store = KeyStore.getInstance(KeyStore.getDefaultType());
            store.load(null, null);
            for (Certificate c : CertificateFactory.getInstance("X.509").generateCertificates(in)) {
                store.setCertificateEntry("ca" + store.size(), c);
            }
            TrustManagerFactory trust = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
            trust.init(store);
            SSLContext context = SSLContext.getInstance("TLS");
            context.init(null, trust.getTrustManagers(), null);
            return context;
        } catch (IOException | GeneralSecurityException e) {
            throw new IllegalStateException("Could not read the certificate file " + caFile, e);
        }
    }

    /** Sends JSON and ignores the answer. */
    void post(String url, Object body) throws IOException {
        try {
            HttpResponse<Void> res = client.send(HttpRequest.newBuilder(URI.create(url)).timeout(Duration.ofSeconds(15)).header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString(JSON.writeValueAsString(body))).build(), HttpResponse.BodyHandlers.discarding());
            if (res.statusCode() >= 300) {
                throw new StatusException(res.statusCode(), "HTTP " + res.statusCode());
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IOException("Stopped", e);
        }
    }

    /** body is a String that is sent as it is, any other object that becomes JSON, or null. */
    public JsonNode call(String method, String url, Object body, Map<String, String> headers, Duration timeout) throws IOException {
        HttpRequest.BodyPublisher send = body == null ? HttpRequest.BodyPublishers.noBody()
                : HttpRequest.BodyPublishers.ofString(body instanceof String s ? s : JSON.writeValueAsString(body));
        HttpRequest.Builder req = HttpRequest.newBuilder(URI.create(url)).method(method, send).timeout(timeout).header("Content-Type", "application/json");
        headers.forEach(req::setHeader);
        try {
            HttpResponse<String> res = client.send(req.build(), HttpResponse.BodyHandlers.ofString());
            if (res.statusCode() >= 300) {
                String text = res.body();
                throw new StatusException(res.statusCode(), "HTTP " + res.statusCode() + ": " + text.substring(0, Math.min(300, text.length())));
            }
            return JSON.readTree(res.body());
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IOException("Stopped", e);
        }
    }
}
