package filetracker.chat;

import static io.restassured.RestAssured.given;
import static org.hamcrest.Matchers.containsString;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import filetracker.chat.ChatService.Message;
import io.quarkus.test.junit.QuarkusTest;
import io.quarkus.test.junit.QuarkusTestProfile;
import io.quarkus.test.junit.TestProfile;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

@QuarkusTest
@TestProfile(ChatTest.AiOff.class)
class ChatTest {
    public static class AiOff implements QuarkusTestProfile {
        @Override
        public Map<String, String> getConfigOverrides() {
            return Map.of("tracker.ollama.url", "http://127.0.0.1:1");
        }
    }

    @Test
    void aiThatIsOffGivesAClearMessage() {
        given().contentType("application/json").body("{\"messages\":[{\"role\":\"user\",\"content\":\"Hi\"}]}").post("/api/chat")
                .then().statusCode(200).body(containsString("Check that Ollama is running"));
    }

    @Test
    void wrongQuestionsAreRefused() {
        for (String body : List.of("{}", "{\"messages\":[]}", "{\"messages\":[{\"role\":\"system\",\"content\":\"x\"}]}", "{\"messages\":[{\"role\":\"user\",\"content\":\" \"}]}")) {
            given().contentType("application/json").body(body).post("/api/chat").then().statusCode(400);
        }
        given().contentType("text/plain").body("x").post("/api/chat").then().statusCode(415);
        assertThrows(IllegalArgumentException.class, () -> ChatService.prepare(List.of(new Message("user", "x".repeat(4001)))));
    }

    @Test
    void longConversationsKeepTheNewestMessages() {
        List<Message> kept = ChatService.prepare(List.of(new Message("user", "old"), new Message("assistant", "x".repeat(7990)), new Message("user", "new question")));
        assertEquals(List.of("new question"), kept.stream().map(Message::content).toList());
    }

    @Test
    void thePagesAreLinked() {
        given().get("/").then().body(containsString("href=\"/chat.html\""));
        given().get("/chat.html").then().statusCode(200).body(containsString("Trakkii Chat Agent"));
    }
}
