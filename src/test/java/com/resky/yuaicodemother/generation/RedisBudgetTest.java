package com.resky.yuaicodemother.generation;

import com.resky.yuaicodemother.config.AiCostControlProperties;
import com.resky.yuaicodemother.exception.AiBudgetExceededException;
import com.resky.yuaicodemother.model.dto.aicost.AiCostReservation;
import com.resky.yuaicodemother.model.enums.AiUsageStatusEnum;
import com.resky.yuaicodemother.service.AiModelUsageService;
import com.resky.yuaicodemother.service.impl.AiCostControlServiceImpl;
import dev.langchain4j.model.output.TokenUsage;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.redisson.api.RedissonClient;
import org.springframework.data.redis.connection.jedis.JedisConnectionFactory;
import org.springframework.data.redis.connection.RedisStandaloneConfiguration;
import org.springframework.data.redis.core.StringRedisTemplate;

import java.time.Instant;
import java.util.concurrent.*;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

@EnabledIfEnvironmentVariable(named = "P0_TEST_REDIS_PORT", matches = "[0-9]+")
class RedisBudgetTest {
    @Test void concurrentHoldsCannotOversubscribeAndUnknownUsageIsNotRefunded() throws Exception {
        var config = new RedisStandaloneConfiguration("127.0.0.1", Integer.parseInt(System.getenv("P0_TEST_REDIS_PORT")));
        config.setDatabase(15);
        var factory = new JedisConnectionFactory(config);
        factory.afterPropertiesSet();
        try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
            var redis = new StringRedisTemplate(factory);
            assertEquals(0L, redis.execute((org.springframework.data.redis.core.RedisCallback<Long>)
                    c -> c.serverCommands().dbSize()), "Use a disposable, empty Redis instance");
            var props = new AiCostControlProperties();
            props.setGlobalTokensPerDay(1000);
            props.setUserTokensPerDay(900);
            var audit = mock(AiModelUsageService.class);
            var cost = new AiCostControlServiceImpl(props, redis, mock(RedissonClient.class), audit, "test");
            var start = new CountDownLatch(1);
            var done = new CountDownLatch(10);
            var winner = new java.util.concurrent.atomic.AtomicInteger();
            var winners = new java.util.concurrent.ConcurrentLinkedQueue<AiCostReservation>();
            var futures = new java.util.ArrayList<Future<?>>();
            for (int i = 0; i < 10; i++) {
                int id = i;
                futures.add(executor.submit(() -> {
                    var r = new AiCostReservation();
                    r.setUserId(id);
                    r.setMaxTokens(2000);
                    r.setStartedAt(Instant.now());
                    r.setTraceId("test-" + id);
                    start.await();
                    try {
                        var hold = cost.hold(r, 600, 600);
                        assertEquals(300, hold.output());
                        winner.incrementAndGet();
                        r.setDispatched(true);
                        r.setRequestCountKey("test-count");
                        winners.add(r);
                        cost.settle(r, hold, null);
                    } catch (AiBudgetExceededException expected) {
                        assertFalse(r.isMetered());
                    } finally {
                        done.countDown();
                    }
                    return null;
                }));
            }
            start.countDown();
            assertTrue(done.await(10, TimeUnit.SECONDS));
            for (var future : futures) future.get();
            assertEquals(1, winner.get());
            var r = winners.element();
            redis.opsForValue().set("test-count", "1");
            cost.fail(r, null, AiUsageStatusEnum.CANCELLED);
            cost.complete(r);
            cost.reportUsage(r, new TokenUsage(9, 1, 10), 1);
            assertEquals("1", redis.opsForValue().get("test-count"));
            assertTrue(r.isPendingUsage());
            verify(audit, times(1)).update(argThat(record -> "PENDING".equals(record.getUsageSource())),
                    any(com.mybatisflex.core.query.QueryWrapper.class));
        } finally { factory.destroy(); }
    }
}
