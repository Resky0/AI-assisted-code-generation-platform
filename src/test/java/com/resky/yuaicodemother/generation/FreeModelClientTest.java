package com.resky.yuaicodemother.generation;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.resky.yuaicodemother.config.AiCostControlProperties;
import com.resky.yuaicodemother.exception.AiBudgetExceededException;
import com.resky.yuaicodemother.generation.FreeModels.Model;
import com.resky.yuaicodemother.generation.FreeModels.Pool;
import com.resky.yuaicodemother.generation.FreeModels.Scene;
import com.resky.yuaicodemother.model.dto.aicost.AiCostReservation;
import com.resky.yuaicodemother.service.*;
import com.resky.yuaicodemother.service.impl.AiCostControlServiceImpl;
import com.sun.net.httpserver.HttpServer;
import dev.langchain4j.agent.tool.Tool;
import dev.langchain4j.model.openai.OpenAiStreamingChatModel;
import dev.langchain4j.service.AiServices;
import dev.langchain4j.service.TokenStream;
import org.junit.jupiter.api.*;
import org.redisson.api.RedissonClient;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.ValueOperations;

import java.io.*;
import java.net.*;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

@Timeout(15)
class FreeModelClientTest {
    interface Generator { TokenStream generate(String prompt); }

    private static final String QUOTA = "{\"error\":{\"code\":\"AllocationQuota.FreeTierOnly\"}}";
    private static final String OK = """
            data: {"id":"1","choices":[{"index":0,"delta":{"role":"assistant","content":"ok"},"finish_reason":"stop"}]}

            data: {"id":"1","choices":[],"usage":{"prompt_tokens":30,"completion_tokens":2,"total_tokens":32}}

            data: [DONE]

            """;
    private static final String TOOL = """
            data: {"id":"2","choices":[{"index":0,"delta":{"role":"assistant","tool_calls":[{"id":"a","type":"function","index":0,"function":{"name":"write","arguments":"{}"}}]},"finish_reason":"tool_calls"}]}

            data: {"id":"2","choices":[],"usage":{"prompt_tokens":30,"completion_tokens":2,"total_tokens":32}}

            data: [DONE]

            """;
    record Reply(int status, String body) {}
    final Queue<Reply> replies = new ConcurrentLinkedQueue<>();
    final List<String> requests = new CopyOnWriteArrayList<>();
    final Set<String> disabled = new HashSet<>();
    final StringRedisTemplate redis = mock(StringRedisTemplate.class);
    final FreeModels models = spy(new FreeModels(redis, new ObjectMapper(), ""));
    final AiCostReservation reservation = new AiCostReservation();
    final GenerationRun run = new GenerationRun(s -> {});
    final AtomicInteger completed = new AtomicInteger();
    final AtomicReference<Throwable> error = new AtomicReference<>();
    final StringBuilder output = new StringBuilder();
    final CountDownLatch connected = new CountDownLatch(1);
    final CountDownLatch disconnected = new CountDownLatch(1);
    HttpServer server;
    FreeModelClient client;
    AiCostControlService cost;

    Model model(String name, boolean confirmed, boolean tools) {
        return new Model(name, 1, true, confirmed, Instant.now().plusSeconds(60),
                EnumSet.allOf(Scene.class), 8192, 2048, true, tools, true);
    }

    @BeforeEach
    void setup() throws Exception {
        reservation.setMaxTokens(4000);
        reservation.setTraceId("test");
        run.bind(reservation);
        var properties = new AiCostControlProperties();
        properties.setEnabled(false);
        cost = new AiCostControlServiceImpl(properties, redis, mock(RedissonClient.class),
                mock(AiModelUsageService.class), "unused");
        doReturn(new Pool("account", "cn-beijing", true, List.of(model("a", true, true),
                model("b", true, true)))).when(models).load();
        when(redis.hasKey(anyString())).thenAnswer(i -> disabled.contains(i.getArgument(0, String.class)));
        ValueOperations<String, String> values = mock(ValueOperations.class);
        when(redis.opsForValue()).thenReturn(values);
        doAnswer(i -> disabled.add(i.getArgument(0, String.class))).when(values).set(anyString(), anyString());
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            try (exchange) {
                requests.add(new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
                Reply reply = replies.poll();
                if (reply == null) {
                    exchange.sendResponseHeaders(200, 0);
                    connected.countDown();
                    try {
                        for (int i = 0; i < 500; i++) {
                            exchange.getResponseBody().write(": ping\n\n".getBytes(StandardCharsets.UTF_8));
                            exchange.getResponseBody().flush();
                            Thread.sleep(10);
                        }
                    } catch (IOException e) { disconnected.countDown(); }
                    catch (InterruptedException e) { Thread.currentThread().interrupt(); }
                } else {
                    byte[] bytes = reply.body().getBytes(StandardCharsets.UTF_8);
                    exchange.sendResponseHeaders(reply.status(), bytes.length);
                    exchange.getResponseBody().write(bytes);
                }
            }
        });
        server.start();
        client = new FreeModelClient(models, cost) {
            @Override
            CompletableFuture<HttpResponse<InputStream>> send(HttpRequest request) {
                return super.send(HttpRequest.newBuilder(request, (k, v) -> true)
                        .uri(URI.create("http://127.0.0.1:" + server.getAddress().getPort())).build());
            }
        };
    }

    @AfterEach void shutdown() { server.stop(0); }

    Generator generator(Scene scene, Object... tools) {
        var model = OpenAiStreamingChatModel.builder().apiKey("mock")
                .baseUrl("https://dashscope.aliyuncs.com/compatible-mode/v1")
                .httpClientBuilder(client.forScene(scene)).modelName("never-paid").build();
        var builder = AiServices.builder(Generator.class).streamingChatModel(model);
        if (tools.length > 0) builder.tools(tools);
        return builder.build();
    }

    void generate(Generator generator) {
        run.execute(() -> generator.generate("SYNTHETIC_MARKER/+")
                .onPartialResponse(output::append).onPartialToolExecutionRequest((i, r) -> {})
                .onRoundUsage((usage, rounds) -> cost.reportUsage(reservation, usage, rounds))
                .onCompleteResponse(response -> completed.incrementAndGet())
                .onError(error::set).start());
    }

    @Test void quotaSwitchesOnceBeforeOutput() throws Exception {
        replies.add(new Reply(403, QUOTA));
        replies.add(new Reply(200, OK));
        reservation.setMaxTokens(1000);
        generate(generator(Scene.HTML));
        assertNull(error.get());
        assertEquals(1, completed.get());
        assertEquals("ok", output.toString());
        assertEquals(2, requests.size());
        assertTrue(requests.getFirst().contains("\"a\""));
        assertTrue(requests.getLast().contains("\"b\""));
        assertTrue(new ObjectMapper().readTree(requests.getLast()).path("max_tokens").asInt() < 1000);
        assertEquals(Set.of("ai:free:exhausted:account:cn-beijing:a"), disabled);
        assertEquals(32, reservation.getTotalTokens());
    }

    @Test void cachedServiceRechecksSharedExhaustionAndOperatorRecovery() {
        Generator cached = generator(Scene.HTML);
        disabled.add("ai:free:exhausted:account:cn-beijing:a");
        replies.add(new Reply(200, OK));
        generate(cached);
        assertTrue(requests.getFirst().contains("\"b\""));
        disabled.clear();
        replies.add(new Reply(200, OK));
        var next = new GenerationRun(s -> {});
        var fresh = new AiCostReservation();
        fresh.setMaxTokens(4000);
        next.bind(fresh);
        next.execute(() -> cached.generate("second").onPartialResponse(output::append)
                .onCompleteResponse(r -> completed.incrementAndGet()).onError(error::set).start());
        assertEquals(2, completed.get());
        assertTrue(requests.getLast().contains("\"a\""));
        assertNull(error.get());
    }

    @Test void allExhaustedStopsWithoutCallingDefaultModel() {
        replies.add(new Reply(403, QUOTA));
        replies.add(new Reply(403, QUOTA));
        generate(generator(Scene.HTML));
        assertNotNull(error.get());
        assertEquals(2, disabled.size());
        assertEquals(2, requests.size());
        assertFalse(requests.stream().anyMatch(r -> r.contains("never-paid")));
    }

    @Test void expiredOrEmptyPoolIsClosed() {
        var expired = new Model("expired", 0, true, true, Instant.EPOCH,
                EnumSet.allOf(Scene.class), 8192, 100, true, true, true);
        var pool = new Pool("account", "cn-beijing", true, List.of(expired));
        assertTrue(models.candidates(pool, Scene.HTML, 10).isEmpty());
        assertTrue(models.candidates(new Pool("account", "cn-beijing", true, List.of()), Scene.VUE, 50).isEmpty());
        var unconfigured = new FreeModels(redis, new ObjectMapper(), "");
        assertThrows(IllegalStateException.class, () -> run.execute(unconfigured::load));
        assertTrue(requests.isEmpty());
    }

    @Test void malformedOrMissingAllowlistNeverSends() {
        doReturn(new Pool("account", "cn-beijing", true, List.of(model("a", false, true),
                model("b", true, false)))).when(models).load();
        generate(generator(Scene.VUE));
        assertNotNull(error.get());
        assertTrue(requests.isEmpty());
    }

    @Test void ordinaryAuthorizationAndRateLimitsNeverSwitch() {
        for (int status : List.of(403, 429, 401)) {
            replies.add(new Reply(status, "{\"error\":{\"code\":\"Denied\"}}"));
            var other = new GenerationRun(s -> {});
            var independent = new AiCostReservation();
            independent.setMaxTokens(4000);
            other.bind(independent);
            other.execute(() -> generator(Scene.HTML).generate("prompt").onPartialResponse(s -> {})
                    .onCompleteResponse(r -> fail()).onError(error::set).start());
            assertNotNull(error.getAndSet(null));
            assertTrue(disabled.isEmpty());
        }
        assertEquals(3, requests.size());
    }

    @Test void noReplayAfterPartialContent() {
        replies.add(new Reply(200, OK.substring(0, OK.indexOf("data: [DONE]")) + "data: " + QUOTA + "\n\n"));
        generate(generator(Scene.HTML));
        assertEquals(1, requests.size());
        assertEquals("ok", output.toString());
        assertEquals(0, completed.get());
        assertNotNull(error.get());
    }

    @Test void stopClosesUpstreamBeforeFirstToken() throws Exception {
        var generator = generator(Scene.HTML);
        Thread worker = Thread.startVirtualThread(() -> generate(generator));
        assertTrue(connected.await(5, TimeUnit.SECONDS));
        assertTrue(run.stop("CANCELLED"));
        assertFalse(run.stop("CANCELLED"));
        assertTrue(worker.join(java.time.Duration.ofSeconds(4)));
        assertTrue(disconnected.await(3, TimeUnit.SECONDS));
        assertTrue(reservation.isPendingUsage());
        assertEquals(0, completed.get());
        assertEquals(1, requests.size());
    }

    static class Writer {
        int writes;
        @Tool("write") public String write() { writes++; return "saved"; }
    }

    @Test void vueToolIsNotRepeatedAfterQuotaError() {
        var writer = new Writer();
        replies.add(new Reply(200, TOOL));
        replies.add(new Reply(403, QUOTA));
        generate(generator(Scene.VUE, writer));
        assertEquals(1, writer.writes);
        assertEquals(2, requests.size());
        assertNotNull(error.get());
    }

    @Test void overrunPreventsToolAndNextRound() {
        var writer = new Writer();
        replies.add(new Reply(200, TOOL.replace("\"total_tokens\":32", "\"total_tokens\":9000")));
        generate(generator(Scene.VUE, writer));
        assertEquals(0, writer.writes);
        assertEquals(1, requests.size());
        assertNotNull(error.get());
        assertEquals(9000, reservation.getTotalTokens());
    }

    @Test void inputOverBudgetNeverLeavesTheProcess() {
        reservation.setMaxTokens(1000);
        assertThrows(AiBudgetExceededException.class, () -> cost.hold(reservation, 1000, 500));
        assertEquals(200, cost.hold(reservation, 800, 500).output());
    }
}
