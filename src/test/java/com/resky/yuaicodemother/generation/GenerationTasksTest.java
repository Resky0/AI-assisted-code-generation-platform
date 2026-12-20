package com.resky.yuaicodemother.generation;

import com.resky.yuaicodemother.config.AiCostControlProperties;
import com.resky.yuaicodemother.exception.BusinessException;
import com.resky.yuaicodemother.model.dto.aicost.AiCostReservation;
import com.resky.yuaicodemother.model.entity.App;
import com.resky.yuaicodemother.model.entity.User;
import com.resky.yuaicodemother.model.enums.AiUsageStatusEnum;
import com.resky.yuaicodemother.service.AiCostControlService;
import com.resky.yuaicodemother.service.AppService;
import org.junit.jupiter.api.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.transaction.support.TransactionTemplate;
import reactor.core.publisher.Flux;

import java.time.Duration;
import java.util.List;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

@Timeout(15)
class GenerationTasksTest {
    private final AppService apps = mock(AppService.class);
    private final AiCostControlService cost = mock(AiCostControlService.class);
    private final JdbcTemplate db = mock(JdbcTemplate.class);
    private final AiCostControlProperties limits = new AiCostControlProperties();
    private final GenerationTasks tasks = new GenerationTasks(apps, cost, limits, db, mock(TransactionTemplate.class));
    private final User owner = new User();
    private final AiCostReservation reservation = new AiCostReservation();

    @BeforeEach
    void setup() {
        owner.setId(12L);
        var app = new App();
        app.setUserId(12L);
        when(apps.getById(1L)).thenReturn(app);
    }

    @AfterEach void shutdown() { tasks.shutdown(); }

    @Test void refreshRecoversBuildingStageAndExpiredEvents() {
        var progress = new TaskProgress("vue");
        progress.append("", "GENERATING");
        for (int i = 0; i < 300; i++) progress.append("x", null);
        progress.append("", "BUILDING");
        var snapshot = progress.after(0).getFirst();
        assertEquals("snapshot", snapshot.event());
        assertEquals("x".repeat(300), snapshot.data().content());
        assertEquals("BUILDING", snapshot.data().phase());
        assertTrue(progress.after(302).isEmpty());
        progress.finish("COMPLETED", null);
        assertEquals("terminal", progress.after(302).getFirst().event());
        assertEquals("COMPLETED", progress.finish("CANCELLED", "late").phase());
    }

    @Test void subscribersAreIndependentAndDeltasAreNotReplayedTwice() throws Exception {
        var progress = new TaskProgress("html");
        var first = progress.subscribe(0).subscribe();
        var second = progress.subscribe(0).next().toFuture();
        first.dispose();
        progress.append("abc", "GENERATING");
        assertEquals("abc", second.get(2, TimeUnit.SECONDS).data().content());
        progress.append("def", null);
        var delta = progress.subscribe(1).next().block(Duration.ofSeconds(2));
        assertEquals("def", delta.data().content());
        assertEquals("2", delta.id());
        assertTrue(progress.after(2).isEmpty());
        assertEquals("abcdef", progress.finish("COMPLETED", null).content());
    }

    @Test void nonOwnerCannotCreateReadSubscribeOrStop() {
        User other = new User();
        other.setId(13L);
        assertThrows(BusinessException.class, () -> tasks.start(1, "abcdefgh", "x", other, "local"));
        assertThrows(BusinessException.class, () -> tasks.latest(1, other));
        assertThrows(BusinessException.class, () -> tasks.events(1, "id", other, 0));
        assertThrows(BusinessException.class, () -> tasks.stop(1, "id", other));
        verifyNoInteractions(cost, db);
    }

    @SuppressWarnings("unchecked")
    private void stored(TaskProgress.View view) {
        when(db.query(anyString(), any(RowMapper.class), any(Object[].class))).thenReturn(List.of(view));
    }

    private CountDownLatch blockUpstream() {
        var connected = new CountDownLatch(1);
        when(apps.chatToGenCode(eq(1L), anyString(), eq(owner), anyString())).thenAnswer(i -> {
            var run = GenerationRun.current();
            run.bind(reservation);
            run.stage("GENERATING");
            return Flux.<String>create(sink -> {
                run.launch(() -> sink, s -> s.error(new CancellationException()));
                sink.next("one");
                connected.countDown();
            });
        });
        return connected;
    }

    @Test void retryAndDisconnectDoNotReleasePermitAndAdminCanStop() throws Exception {
        var connected = blockUpstream();
        var task = tasks.start(1, "abcdefgh", "test", owner, "local");
        assertTrue(connected.await(3, TimeUnit.SECONDS));
        stored(task);
        assertEquals(task.taskId(), tasks.start(1, "abcdefgh", "test", owner, "local").taskId());
        var subscription = tasks.events(1, task.taskId(), owner, 0).subscribe();
        subscription.dispose();
        verifyNoInteractions(cost);
        var other = tasks.events(1, task.taskId(), owner, 0)
                .filter(event -> "terminal".equals(event.event())).next().toFuture();
        User admin = new User();
        admin.setId(11L);
        admin.setUserRole("admin");
        tasks.stop(1, task.taskId(), admin);
        assertEquals("CANCELLED", other.get(3, TimeUnit.SECONDS).data().phase());
        verify(cost).fail(reservation, null, AiUsageStatusEnum.CANCELLED);
        verify(apps).chatToGenCode(1L, "test", owner, "local");
    }

    @Test void timeoutWithoutSubscriberCancelsWorker() throws Exception {
        var connected = blockUpstream();
        limits.setMaxExecutionTime(Duration.ofMillis(400));
        tasks.start(1, "abcdefgh", "test", owner, "local");
        assertTrue(connected.await(2, TimeUnit.SECONDS));
        verify(cost, timeout(3000)).fail(reservation, null, AiUsageStatusEnum.CANCELLED);
        verify(cost, never()).complete(any());
    }

    @Test void completionAndStopHaveOneWinner() throws Exception {
        for (int iteration = 0; iteration < 40; iteration++) {
            var run = new GenerationRun(stage -> {});
            var closes = new AtomicInteger();
            run.launch(Object::new, value -> closes.incrementAndGet());
            Thread stop = Thread.startVirtualThread(() -> run.stop("CANCELLED"));
            Thread complete = Thread.startVirtualThread(run::seal);
            stop.join();
            complete.join();
            assertFalse(run.stop("CANCELLED"));
            assertEquals(run.stopped() == null ? 0 : 1, closes.get());
        }
    }
}
