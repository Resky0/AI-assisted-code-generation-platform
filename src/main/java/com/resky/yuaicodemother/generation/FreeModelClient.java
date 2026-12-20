package com.resky.yuaicodemother.generation;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.resky.yuaicodemother.generation.FreeModels.Model;
import com.resky.yuaicodemother.generation.FreeModels.Pool;
import com.resky.yuaicodemother.generation.FreeModels.Scene;
import com.resky.yuaicodemother.service.AiCostControlService;
import dev.langchain4j.http.client.*;
import dev.langchain4j.http.client.sse.*;
import dev.langchain4j.model.output.TokenUsage;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Component;

import java.io.*;
import java.net.URI;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.HashSet;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;

/** Select after the SDK assembles the full history and tool schemas, even on a cache hit. */
@Component
@Slf4j
public class FreeModelClient {
    private static final String ENDPOINT = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions";
    private static final ObjectMapper JSON = new ObjectMapper();
    private final java.net.http.HttpClient client = java.net.http.HttpClient.newBuilder()
            .connectTimeout(Duration.ofSeconds(15)).build();
    private final FreeModels models;
    private final AiCostControlService cost;

    public FreeModelClient(FreeModels models, AiCostControlService cost) {
        this.models = models;
        this.cost = cost;
    }

    public HttpClientBuilder forScene(Scene scene) { return new Transport(scene); }

    private final class Transport implements HttpClient, HttpClientBuilder {
        private final Scene scene;
        private Duration connect = Duration.ofSeconds(15);
        private Duration read = Duration.ofMinutes(10);
        Transport(Scene scene) { this.scene = scene; }
        public Duration connectTimeout() { return connect; }
        public HttpClientBuilder connectTimeout(Duration timeout) { connect = timeout; return this; }
        public Duration readTimeout() { return read; }
        public HttpClientBuilder readTimeout(Duration timeout) { read = timeout; return this; }
        public HttpClient build() { return this; }
        public SuccessfulHttpResponse execute(HttpRequest request) { return invoke(request, scene, null); }
        public void execute(HttpRequest request, ServerSentEventParser parser, ServerSentEventListener listener) {
            // Deliberately synchronous on the task virtual thread, including nested tool rounds.
            try {
                invoke(request, scene, listener);
                GenerationRun.current().check();
                listener.onClose();
            } catch (RuntimeException error) {
                listener.onError(error);
            }
        }
    }

    SuccessfulHttpResponse invoke(HttpRequest request, Scene scene, ServerSentEventListener listener) {
        GenerationRun run = GenerationRun.current();
        run.check();
        if (!ENDPOINT.equals(request.url())) throw run.reject("未确认的模型服务地址，已阻止调用。");
        Pool pool = models.load();
        ObjectNode payload;
        try {
            payload = (ObjectNode) JSON.readTree(request.body());
        } catch (IOException e) {
            throw run.reject("模型请求格式无效。");
        }
        payload.put("enable_thinking", scene == Scene.VUE && pool.vueThinking());
        if (listener != null) payload.putObject("stream_options").put("include_usage", true);
        // Conservative UTF-8 byte estimate including framing margin.
        long input = request.body().getBytes(StandardCharsets.UTF_8).length + 256L;
        int cap = payload.path("max_tokens").asInt(8192);
        var tried = new HashSet<String>();
        long deadline = System.nanoTime() + Duration.ofSeconds(45).toNanos();
        for (Model model : models.candidates(pool, scene, input)) {
            run.check();
            if (tried.size() >= 3 || System.nanoTime() >= deadline) break;
            if (run.pinned() != null && !model.code().equals(run.pinned())) continue;
            if (models.exhausted(pool, model) || !tried.add(model.code())) continue;
            if (System.nanoTime() >= deadline || !model.expiresAt().isAfter(java.time.Instant.now())) break;
            int output = Math.min(cap, Math.min(model.maxOutput(), model.contextTokens() - (int) input));
            var reservation = run.reservation();
            var hold = cost.hold(reservation, input, output);
            var round = new Round();
            long start = System.nanoTime();
            String outcome = "FAILED";
            try {
                payload.put("model", model.code()).put("max_tokens", hold.output());
                payload.remove("max_completion_tokens");
                reservation.setSelectedModel(model.code());
                var result = exchange(request, payload.toString(), listener, round);
                if (listener != null) run.pin(model.code());
                outcome = "SUCCESS";
                return result;
            } catch (FreeTierExhausted exhausted) {
                outcome = "FREE_TIER_EXHAUSTED";
                models.disable(pool, model);
                run.check();
                if (run.hasOutput() || run.pinned() != null) {
                    throw run.reject("免费额度已耗尽，已保留部分结果，不会重新生成。");
                }
                if (round.usage == null) round.usage = new TokenUsage(0, 0, 0);
            } catch (IOException | ExecutionException failure) {
                run.check();
                throw run.reject("模型连接中断，已停止生成。");
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
                throw run.reject("模型请求已中断。");
            } finally {
                run.detach();
                log.info("trace={} scene={} model={} attempt={} result={} elapsedMs={}",
                        reservation.getTraceId(), scene, model.code(), tried.size(),
                        run.stopped() == null ? outcome : run.stopped(), (System.nanoTime() - start) / 1_000_000);
                cost.settle(reservation, hold, round.sent ? round.usage : new TokenUsage(0, 0, 0));
            }
        }
        throw run.reject("当前没有可用的已确认免费模型，已停止调用。");
    }

    private static final class Round {
        boolean sent;
        TokenUsage usage;
    }
    private static final class FreeTierExhausted extends RuntimeException {}

    static boolean exhaustedError(JsonNode json) {
        return "AllocationQuota.FreeTierOnly".equals(json.path("error").path("code").asText())
                || "AllocationQuota.FreeTierOnly".equals(json.path("code").asText());
    }

    CompletableFuture<HttpResponse<InputStream>> send(java.net.http.HttpRequest request) {
        return client.sendAsync(request, HttpResponse.BodyHandlers.ofInputStream());
    }

    private SuccessfulHttpResponse exchange(HttpRequest original, String body, ServerSentEventListener listener, Round round)
            throws IOException, ExecutionException, InterruptedException {
        var run = GenerationRun.current();
        var builder = java.net.http.HttpRequest.newBuilder(URI.create(ENDPOINT))
                .timeout(Duration.ofMinutes(10)).header("Content-Type", "application/json")
                .POST(java.net.http.HttpRequest.BodyPublishers.ofString(body));
        original.headers().forEach((key, values) -> {
            if (key.equalsIgnoreCase("Authorization")) values.forEach(value -> builder.header(key, value));
        });
        var future = run.launch(() -> {
            var pending = send(builder.build());
            round.sent = true;
            run.reservation().setDispatched(true);
            return pending;
        }, pending -> pending.cancel(true));
        HttpResponse<InputStream> response = future.get();
        try (InputStream stream = response.body()) {
            run.launch(() -> stream, open -> {
                try { open.close(); } catch (IOException ignored) { }
            });
            int status = response.statusCode();
            if (status < 200 || status >= 300) {
                byte[] bytes = stream.readNBytes(65536);
                try {
                    JsonNode error = JSON.readTree(bytes);
                    if (error != null && exhaustedError(error)) throw new FreeTierExhausted();
                } catch (IOException ignored) { }
                throw run.reject(switch (status) {
                    case 401, 403 -> "模型授权失败，请检查服务配置。";
                    case 429 -> "模型服务限流，请稍后重试。";
                    default -> "模型服务暂不可用。";
                });
            }
            var result = SuccessfulHttpResponse.builder().statusCode(status).headers(response.headers().map());
            if (listener == null) {
                String json = new String(stream.readAllBytes(), StandardCharsets.UTF_8);
                inspect(JSON.readTree(json), round);
                run.check();
                return result.body(json).build();
            }
            listener.onOpen(result.build());
            var reader = new BufferedReader(new InputStreamReader(stream, StandardCharsets.UTF_8));
            for (String line; (line = reader.readLine()) != null;) {
                run.check();
                if (!line.startsWith("data:")) continue;
                String data = line.substring(5).trim();
                if (data.isEmpty()) continue;
                if ("[DONE]".equals(data)) return null;
                JsonNode event = JSON.readTree(data);
                inspect(event, round);
                JsonNode delta = event.path("choices").path(0).path("delta");
                if (!delta.path("content").asText("").isEmpty() || delta.path("tool_calls").size() > 0) {
                    run.markOutput();
                }
                listener.onEvent(new ServerSentEvent(null, data));
            }
            throw new EOFException();
        }
    }

    private static void inspect(JsonNode event, Round round) {
        if (exhaustedError(event)) throw new FreeTierExhausted();
        if (event.hasNonNull("error")) throw GenerationRun.current().reject("模型服务返回错误，已停止生成。");
        JsonNode usage = event.path("usage");
        int total = usage.path("total_tokens").asInt(-1);
        if (total > 0) round.usage = new TokenUsage(usage.path("prompt_tokens").asInt(),
                usage.path("completion_tokens").asInt(), total);
    }
}
