package com.resky.yuaicodemother.generation;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.Comparator;
import java.util.List;
import java.util.Set;

@Component
public final class FreeModels {
    public enum Scene { NAME, ROUTING, HTML, MULTI_FILE, VUE }
    public record Model(String code, int priority, boolean enabled, boolean freeOnlyConfirmed,
                        Instant expiresAt, Set<Scene> scenes, int contextTokens, int maxOutput,
                        boolean streaming, boolean multiRoundTools, boolean thinking) {
        boolean supports(Scene scene, long input, boolean vueThinking) {
            if (!valid(code) || !enabled || !freeOnlyConfirmed || expiresAt == null
                    || !expiresAt.isAfter(Instant.now()) || scenes == null || !scenes.contains(scene)
                    || maxOutput < 1 || contextTokens <= input) return false;
            return switch (scene) {
                case NAME, ROUTING -> true;
                case HTML, MULTI_FILE -> streaming;
                case VUE -> streaming && multiRoundTools && (!vueThinking || thinking);
            };
        }
    }

    public record Pool(String account, String region, boolean vueThinking, List<Model> models) {
        String key(Model model) {
            return "ai:free:exhausted:" + account + ":" + region + ":" + model.code();
        }
    }

    private final StringRedisTemplate redis;
    private final ObjectMapper mapper;
    private final String file;

    public FreeModels(StringRedisTemplate redis, ObjectMapper mapper,
                      @Value("${ai.free-pool-file:}") String file) {
        this.redis = redis;
        this.mapper = mapper;
        this.file = file;
    }

    private static boolean valid(String id) {
        return id != null && id.matches("[a-zA-Z0-9._-]{1,100}");
    }

    // Read for each call, including calls made by already cached AI services.
    Pool load() {
        if (!file.isBlank()) {
            try {
                Pool pool = mapper.readValue(Files.readAllBytes(Path.of(file)), Pool.class);
                if (pool != null && valid(pool.account()) && "cn-beijing".equals(pool.region())
                        && pool.models() != null) return pool;
            } catch (IOException | RuntimeException ignored) {
                // Do not print the file contents, or fall back to the configured paid model.
            }
        }
        throw GenerationRun.current().reject("免费模型白名单未配置或无效，已阻止调用。");
    }

    List<Model> candidates(Pool pool, Scene scene, long input) {
        return pool.models().stream().filter(m -> m != null && m.supports(scene, input, pool.vueThinking()))
                .sorted(Comparator.comparingInt(Model::priority)).toList();
    }

    boolean exhausted(Pool pool, Model model) {
        return !Boolean.FALSE.equals(redis.hasKey(pool.key(model)));
    }

    void disable(Pool pool, Model model) {
        redis.opsForValue().set(pool.key(model), Instant.now().toString());
    }
}
