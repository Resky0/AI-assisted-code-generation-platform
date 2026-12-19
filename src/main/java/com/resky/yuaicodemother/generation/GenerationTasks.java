package com.resky.yuaicodemother.generation;

import com.resky.yuaicodemother.config.AiCostControlProperties;
import com.resky.yuaicodemother.constant.UserConstant;
import com.resky.yuaicodemother.exception.*;
import com.resky.yuaicodemother.generation.TaskProgress.View;
import com.resky.yuaicodemother.model.entity.App;
import com.resky.yuaicodemother.model.entity.User;
import com.resky.yuaicodemother.model.enums.AiUsageStatusEnum;
import com.resky.yuaicodemother.service.AiCostControlService;
import com.resky.yuaicodemother.service.AppService;
import dev.langchain4j.service.TokenStreamLimitException;
import jakarta.annotation.PreDestroy;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.boot.ApplicationRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.http.codec.ServerSentEvent;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;
import reactor.core.publisher.Flux;

import java.util.List;
import java.util.UUID;
import java.util.concurrent.*;

@Service
@Slf4j
@RequiredArgsConstructor
public class GenerationTasks {
    private final AppService apps;
    private final AiCostControlService cost;
    private final AiCostControlProperties limits;
    private final JdbcTemplate db;
    private final TransactionTemplate tx;
    private final ConcurrentMap<String, Worker> workers = new ConcurrentHashMap<>();
    private final ScheduledExecutorService clock = Executors.newScheduledThreadPool(2,
            Thread.ofVirtual().name("generation-timeout").factory());

    private static final class Worker {
        final TaskProgress progress;
        final GenerationRun run;
        Worker(String id) {
            progress = new TaskProgress(id);
            run = new GenerationRun(phase -> progress.append("", phase));
        }
    }

    // This deployment runs one application instance. A JVM restart cannot resume tools safely.
    @Bean
    ApplicationRunner recoverInterruptedGeneration() {
        return args -> tx.executeWithoutResult(status -> {
            db.update("""
                    UPDATE ai_model_usage u JOIN generation_task t ON u.appId=t.activeApp
                    SET u.status='CANCELLED', u.usageSource='PENDING', u.finishedTime=NOW(),
                        u.errorMessage='WorkerInterrupted'
                    WHERE u.status='RUNNING' AND u.userId=t.userId AND u.startedTime>=TIMESTAMP(t.createdAt)-INTERVAL 1 SECOND
                    """);
            db.update("""
                    UPDATE app a JOIN generation_task t ON a.id=t.activeApp
                    SET a.generationStatus='FAILED' WHERE a.generationStatus='GENERATING'
                    """);
            db.update("""
                    UPDATE generation_task SET phase='INTERRUPTED', activeApp=NULL, seq=seq+1,
                    reason='服务重启，生成已中断。请核对已保存的文件后重试。' WHERE activeApp IS NOT NULL
                    """);
        });
    }

    @PreDestroy
    void shutdown() {
        workers.values().forEach(w -> w.run.stop("INTERRUPTED"));
        clock.shutdownNow();
    }

    private App authorize(long appId, User user, boolean adminAllowed) {
        App app = apps.getById(appId);
        if (app == null) throw new BusinessException(ErrorCode.NOT_FOUND_ERROR);
        if (!app.getUserId().equals(user.getId()) && !(adminAllowed && UserConstant.ADMIN_ROLE.equals(user.getUserRole()))) {
            throw new BusinessException(ErrorCode.NO_AUTH_ERROR);
        }
        return app;
    }

    private List<View> query(String where, Object... args) {
        return db.query("SELECT taskId, seq, phase, snapshot, reason, activeApp FROM generation_task WHERE " + where,
                (rs, n) -> new View(rs.getString(1), rs.getLong(2), rs.getString(3), rs.getString(4),
                        rs.getString(5), rs.getObject(6) == null), args);
    }

    private View live(View stored) {
        Worker worker = workers.get(stored.taskId());
        return worker == null ? stored : worker.progress.snapshot();
    }

    public View latest(long appId, User user) {
        App app = authorize(appId, user, true);
        var found = query("appId=? AND userId=? ORDER BY id DESC LIMIT 1", appId, app.getUserId());
        return found.isEmpty() ? null : live(found.getFirst());
    }

    private View find(long appId, String id, User user) {
        App app = authorize(appId, user, true);
        var found = query("taskId=? AND appId=? AND userId=?", id, appId, app.getUserId());
        if (found.isEmpty()) throw new BusinessException(ErrorCode.NOT_FOUND_ERROR);
        return found.getFirst();
    }

    public Flux<ServerSentEvent<View>> events(long appId, String id, User user, long cursor) {
        View stored = find(appId, id, user);
        Worker worker = workers.get(stored.taskId());
        if (worker != null) return worker.progress.subscribe(cursor);
        View terminal = stored.terminal() ? stored : find(appId, id, user);
        return Flux.just(TaskProgress.event(terminal.terminal() ? "terminal" : "snapshot", terminal));
    }

    public View stop(long appId, String id, User user) {
        View stored = find(appId, id, user);
        Worker worker = workers.get(stored.taskId());
        if (worker == null) return stored;
        worker.run.stop("CANCELLED");
        return worker.progress.snapshot();
    }

    public synchronized View start(long appId, String key, String prompt, User user, String ip) {
        authorize(appId, user, false);
        if (key == null || !key.matches("[A-Za-z0-9_-]{8,80}") || prompt == null || prompt.isBlank()
                || prompt.length() > Math.max(limits.getInitialPromptMaxChars(), limits.getEditPromptMaxChars())) {
            throw new BusinessException(ErrorCode.PARAMS_ERROR);
        }
        var duplicate = query("appId=? AND userId=? AND requestKey=?", appId, user.getId(), key);
        if (!duplicate.isEmpty()) return live(duplicate.getFirst());
        var active = query("activeApp=?", appId);
        if (!active.isEmpty()) throw new BusinessException(ErrorCode.AI_BUSY, "此应用已有生成任务，请恢复进度");
        String id = UUID.randomUUID().toString();
        Worker worker = new Worker(id);
        db.update("""
                INSERT INTO generation_task(taskId,appId,userId,requestKey,activeApp,phase,snapshot)
                VALUES(?,?,?,?,?,'STARTING','')
                """, id, appId, user.getId(), key, appId);
        workers.put(id, worker);
        Thread.ofVirtual().name("generate-" + id).start(() -> execute(worker, appId, prompt, user, ip));
        return worker.progress.snapshot();
    }

    private void execute(Worker worker, long appId, String prompt, User user, String ip) {
        var run = worker.run;
        var progress = worker.progress;
        String id = progress.snapshot().taskId();
        long start = System.nanoTime();
        var timeout = clock.schedule(() -> run.stop("TIMED_OUT"),
                Math.min(limits.getMaxExecutionTime().toMillis(), Math.max(1, limits.getLeaseTime().toMillis() - 5000)),
                TimeUnit.MILLISECONDS);
        String state = "COMPLETED";
        String message = null;
        try {
            run.execute(() -> {
                long[] saved = {0};
                apps.chatToGenCode(appId, prompt, user, ip).doOnNext(chunk -> {
                    run.check();
                    progress.append(chunk, null);
                    if (System.nanoTime() - saved[0] > 2_000_000_000L) {
                        View v = progress.snapshot();
                        db.update("UPDATE generation_task SET snapshot=?, seq=?, phase=? WHERE taskId=? AND activeApp IS NOT NULL",
                                v.content(), v.seq(), v.phase(), id);
                        saved[0] = System.nanoTime();
                    }
                }).blockLast();
            });
        } catch (RuntimeException e) {
            state = "FAILED";
            message = failure(run, e);
            log.warn("task={} type={}", id, e.getClass().getSimpleName());
        } finally {
            run.seal();
            timeout.cancel(false);
        }
        if (run.stopped() != null) {
            state = run.stopped();
            message = switch (state) {
                case "TIMED_OUT" -> "生成超时，任务已停止。";
                case "CANCELLED" -> "已停止生成。";
                default -> "生成中断。";
            };
        }
        var r = run.reservation();
        if (r != null) {
            if ("COMPLETED".equals(state)) cost.complete(r);
            else cost.fail(r, null, run.stopped() != null ? AiUsageStatusEnum.CANCELLED
                    : r.isBudgetExceeded() ? AiUsageStatusEnum.BUDGET_EXCEEDED : AiUsageStatusEnum.FAILED);
        }
        View last = progress.snapshot();
        View result = new View(id, last.seq() + 1, state, last.content(), message, true);
        log.info("task={} trace={} status={} elapsedMs={}", id, r == null ? "-" : r.getTraceId(),
                state, (System.nanoTime() - start) / 1_000_000);
        retryPersistence(worker, appId, result);
    }

    private void retryPersistence(Worker worker, long appId, View result) {
        String id = result.taskId();
        TaskProgress progress = worker.progress;
        for (int attempt = 0; attempt < 3; attempt++) {
            try {
                tx.executeWithoutResult(status -> {
                    int updated = db.update("""
                            UPDATE generation_task SET snapshot=?, seq=?, phase=?, reason=?, activeApp=NULL
                            WHERE taskId=? AND activeApp IS NOT NULL
                            """, result.content(), result.seq(), result.phase(), result.reason(), id);
                    if (updated == 0) return;
                    db.update("UPDATE app SET generationStatus=? WHERE id=? AND generationStatus='GENERATING'",
                            "COMPLETED".equals(result.phase()) ? "READY" : "FAILED", appId);
                });
                progress.finish(result.phase(), result.reason());
                workers.remove(id, worker);
                return;
            } catch (RuntimeException e) {
                log.error("task={} persistenceFailure={}", id, e.getClass().getSimpleName());
                java.util.concurrent.locks.LockSupport.parkNanos(500_000_000L);
            }
        }
        // Clients still need a definite terminal event if the database is down.
        progress.finish(result.phase(), result.reason());
        if (!clock.isShutdown()) {
            clock.schedule(() -> retryPersistence(worker, appId, result), 10, TimeUnit.SECONDS);
        }
    }

    private String failure(GenerationRun run, Throwable error) {
        if (run.problem() != null) return run.problem();
        for (Throwable cause = error; cause != null; cause = cause.getCause()) {
            if (cause instanceof AiBudgetExceededException || cause instanceof TokenStreamLimitException) {
                if (run.reservation() != null) run.reservation().setBudgetExceeded(true);
                return "本次生成已达到预算或轮次上限。";
            }
            if (cause instanceof BusinessException business) {
                if (business.getCode() == ErrorCode.AI_QUOTA_EXCEEDED.getCode()) return "今日生成次数已用完。";
                if (business.getCode() == ErrorCode.AI_BUDGET_EXCEEDED.getCode()) return "今日 Token 预算已用完。";
                if (business.getCode() == ErrorCode.AI_BUSY.getCode()) return "生成服务繁忙，请稍后重试。";
                return business.getMessage();
            }
            if (cause instanceof dev.langchain4j.service.IncompleteStreamException) return cause.getMessage();
        }
        return "生成中断，已保留收到的内容。";
    }
}
