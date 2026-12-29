package filetracker.demo;

import static io.restassured.RestAssured.given;
import static org.hamcrest.Matchers.containsString;
import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertThrows;

import io.quarkus.test.junit.QuarkusTest;
import org.junit.jupiter.api.Test;

/** The web part, with the demo switched off as it is by default. */
@QuarkusTest
class DemoSafetyTest {
    @Test
    void demoRefusesAnElasticThatIsNotLocal() {
        assertThrows(IllegalStateException.class, () -> Demo.refuseIfNotLocal("https://elastic.example.com:9200"));
        assertThrows(IllegalStateException.class, () -> Demo.refuseIfNotLocal("http://localhost.example.com:9200"));
        assertDoesNotThrow(() -> Demo.refuseIfNotLocal("http://localhost:9200"));
    }

    @Test
    void demoButtonsDoNotExistByDefault() {
        given().get("/api/demo").then().statusCode(404);
        given().contentType("application/json").body("{\"action\":\"load\",\"name\":\"easy\"}").post("/api/demo").then().statusCode(404);
    }

    @Test
    void otherPagesCannotPressTheButtons() {
        given().contentType("text/plain").body("{\"action\":\"load\",\"name\":\"easy\"}").post("/api/demo").then().statusCode(415);
    }

    @Test
    void pageAndApiAnswer() {
        given().get("/").then().statusCode(200).body(containsString("File transfer status"));
        given().get("/api/page").then().statusCode(200).body(containsString("\"ready\":false"));
        given().get("/api/report").then().statusCode(200);
    }
}
