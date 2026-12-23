package com.resky.yuaicodemother.generation;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.resky.yuaicodemother.YuAiCodeMotherApplication;
import com.resky.yuaicodemother.config.StreamingChatModelConfig;
import com.resky.yuaicodemother.config.ReasoningStreamingChatModelConfig;
import com.resky.yuaicodemother.manager.CosManager;
import com.resky.yuaicodemother.model.entity.App;
import com.resky.yuaicodemother.model.entity.User;
import com.resky.yuaicodemother.service.*;
import com.resky.yuaicodemother.service.impl.ScreenshotServiceImpl;
import com.resky.yuaicodemother.utils.WebScreenshotUtils;
import com.sun.net.httpserver.HttpServer;
import org.springframework.boot.SpringApplication;
import org.springframework.data.redis.core.StringRedisTemplate;

import java.io.*;
import java.net.*;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.time.Instant;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.CompletableFuture;

/** Run only in the disposable, isolated Compose stack. No COS or provider network calls. */
public class ContainerSmoke {
    static final ObjectMapper JSON = new ObjectMapper();

    static String chunk(Map<String, ?> delta, String reason) throws IOException {
        var choice = Map.of("index", 0, "delta", delta, "finish_reason", reason);
        var response = Map.of("id", "test", "choices", List.of(choice),
                "usage", Map.of("prompt_tokens", 120, "completion_tokens", 40, "total_tokens", 160));
        return "data: " + JSON.writeValueAsString(response) + "\n\ndata: [DONE]\n\n";
    }

    static String write(String key, String path, String content) throws IOException {
        var args = JSON.writeValueAsString(Map.of("relativeFilePath", path, "content", content));
        var tool = Map.of("id", key, "type", "function", "index", 0,
                "function", Map.of("name", "writeFile", "arguments", args));
        return chunk(Map.of("role", "assistant", "tool_calls", List.of(tool)), "tool_calls");
    }

    static void require(boolean ok, String check) {
        if (!ok) throw new AssertionError(check);
    }

    // Nginx starts before the fixture and may still cache an unresolved backend.
    static void awaitProxy() throws Exception {
        try (var client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build()) {
            var request = HttpRequest.newBuilder(URI.create("http://frontend/api/health/"))
                    .timeout(Duration.ofSeconds(3)).GET().build();
            long deadline = System.nanoTime() + Duration.ofSeconds(45).toNanos();
            while (System.nanoTime() < deadline) {
                try {
                    var response = client.send(request, HttpResponse.BodyHandlers.discarding());
                    if (response.statusCode() == 200) return;
                    require(Set.of(502, 503, 504).contains(response.statusCode()), "proxy health");
                } catch (ConnectException | HttpTimeoutException transientFailure) {
                    // Only retry the read-only readiness probe.
                }
                Thread.sleep(500);
            }
            throw new AssertionError("proxy readiness timeout");
        }
    }

    public static void main(String[] args) throws Exception {
        require("mock".equals(System.getenv("AI_API_KEY")) && "mock".equals(System.getenv("COS_SECRET_ID"))
                && "http://unreachable.invalid".equals(System.getenv("PUBLIC_ORIGIN"))
                && "isolated".equals(System.getenv("P0_SMOKE")), "refusing non-test configuration");
        String page = "<!doctype html><html><body><h1>P0_SMOKE_CONTENT</h1></body></html>";
        Queue<String> replies = new java.util.concurrent.ConcurrentLinkedQueue<>();
        replies.add(chunk(Map.of("role", "assistant", "content", page), "stop"));
        replies.add(write("tool1", "index.html", page));
        replies.add(write("tool2", "package.json",
                "{\"name\":\"fixture\",\"scripts\":{\"build\":\"mkdir -p dist && cp index.html dist/index.html\"}}"));
        replies.add(chunk(Map.of("role", "assistant", "content", "built"), "stop"));

        HttpServer provider = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        provider.createContext("/", exchange -> {
            try (exchange) {
                exchange.getRequestBody().readAllBytes();
                byte[] data = replies.remove().getBytes(StandardCharsets.UTF_8);
                exchange.sendResponseHeaders(200, data.length);
                exchange.getResponseBody().write(data);
            }
        });
        provider.start();
        try (var context = SpringApplication.run(YuAiCodeMotherApplication.class, "--server.port=8123")) {
            awaitProxy();
            Path file = Files.createTempFile("mock-models", ".json");
            var mapper = context.getBean(ObjectMapper.class);
            var candidate = new FreeModels.Model("mock", 1, true, true, Instant.now().plusSeconds(300),
                    EnumSet.allOf(FreeModels.Scene.class), 100000, 2048, true, true, true);
            mapper.writeValue(file.toFile(), new FreeModels.Pool("mock", "cn-beijing", false, List.of(candidate)));
            var pool = new FreeModels(context.getBean(StringRedisTemplate.class), mapper, file.toString());
            var transport = new FreeModelClient(pool, context.getBean(AiCostControlService.class)) {
                @Override CompletableFuture<HttpResponse<InputStream>> send(HttpRequest request) {
                    return super.send(HttpRequest.newBuilder(request, (k, v) -> true)
                            .uri(URI.create("http://127.0.0.1:" + provider.getAddress().getPort())).build());
                }
            };
            context.getBean(StreamingChatModelConfig.class).setFreeModelClient(transport);
            context.getBean(ReasoningStreamingChatModelConfig.class).setFreeModelClient(transport);
            var field = ScreenshotServiceImpl.class.getDeclaredField("cosManager");
            field.setAccessible(true);
            field.set(context.getBean(ScreenshotServiceImpl.class), new CosManager() {
                @Override public String uploadFile(String key, File image) {
                    try {
                        var img = javax.imageio.ImageIO.read(image);
                        require(img != null && img.getWidth() > 0 && image.length() > 1000, "empty screenshot");
                        return "https://mock.invalid" + key;
                    } catch (IOException e) { throw new UncheckedIOException(e); }
                }
            });
            var apps = context.getBean(AppService.class);
            var tasks = context.getBean(GenerationTasks.class);
            var user = new User();
            user.setId(System.currentTimeMillis());
            user.setUserRole("admin");
            for (String type : List.of("html", "vue_project")) {
                var app = new App();
                app.setAppName("smoke");
                app.setCodeGenType(type);
                app.setUserId(user.getId());
                app.setGenerationStatus("INIT");
                app.setInitPrompt("P0_SYNTHETIC_PRIVATE_18+/=");
                require(apps.save(app), "save");
                long id = app.getId();
                var task = tasks.start(id, "test-run", app.getInitPrompt(), user, "127.0.0.1");
                for (int i = 0; i < 600 && !task.terminal(); i++) {
                    Thread.sleep(100);
                    task = tasks.latest(id, user);
                }
                require("COMPLETED".equals(task.phase()), "generation did not complete");
                for (int i = 0; i < 50 && !"READY".equals(apps.getById(id).getGenerationStatus()); i++) Thread.sleep(100);
                require("READY".equals(apps.getById(id).getGenerationStatus()), "not ready");
                String entry = type.equals("vue_project") ? "/dist/index.html" : "/index.html";
                var preview = URI.create("http://frontend/api/static/" + type + "_" + id + entry);
                try (InputStream data = preview.toURL().openStream()) {
                    require(new String(data.readAllBytes(), StandardCharsets.UTF_8).contains("P0_SMOKE_CONTENT"), "preview");
                }
                String link = apps.deployApp(id, user);
                require(link.startsWith("http://unreachable.invalid/dist/"), "public link");
                String path = URI.create(link).getPath();
                String internal = "http://frontend" + path;
                try (InputStream data = URI.create(internal).toURL().openStream()) {
                    require(new String(data.readAllBytes(), StandardCharsets.UTF_8).contains("P0_SMOKE_CONTENT"), "page");
                }
                // Browser navigation and script readiness alone can consume 30 + 10 seconds.
                for (int i = 0; i < 600 && apps.getById(id).getCover() == null; i++) Thread.sleep(100);
                String cover = apps.getById(id).getCover();
                require(cover != null && cover.startsWith("https://mock.invalid/"), "cover not persisted");
                System.out.println("PASS generation, publish and cover writeback " + type);
            }
            require(replies.isEmpty(), "missing tool rounds");
            new WebScreenshotUtils().destroy();
        } finally { provider.stop(0); }
    }
}
