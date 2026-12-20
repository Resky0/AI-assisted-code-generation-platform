package com.resky.yuaicodemother.generation;

import com.resky.yuaicodemother.model.dto.aicost.AiCostReservation;
import lombok.extern.slf4j.Slf4j;

import java.util.concurrent.CancellationException;
import java.util.function.Consumer;
import java.util.function.Supplier;

/** Every provider call, tool and build runs on the same dedicated virtual thread. */
@Slf4j
public final class GenerationRun {
    private static final ThreadLocal<GenerationRun> CURRENT = new ThreadLocal<>();
    private final Consumer<String> stage;
    private Runnable abort;
    private volatile String stopped;
    private boolean sealed;
    private long stopAt;
    private volatile AiCostReservation reservation;
    private boolean output;
    private String pinnedModel;
    private String problem;

    public GenerationRun(Consumer<String> stage) { this.stage = stage; }

    public static GenerationRun current() {
        GenerationRun run = CURRENT.get();
        if (run == null) throw new IllegalStateException("模型调用缺少生成任务");
        return run;
    }

    public static boolean managed() { return CURRENT.get() != null; }

    public static void checkpoint() {
        GenerationRun run = CURRENT.get();
        if (run != null) run.check();
    }

    public void execute(Runnable worker) {
        CURRENT.set(this);
        try { check(); worker.run(); }
        finally { CURRENT.remove(); }
    }

    public void bind(AiCostReservation value) { reservation = value; }
    public AiCostReservation reservation() { return reservation; }
    public String stopped() { return stopped; }
    public boolean hasOutput() { return output; }
    public void markOutput() { output = true; }
    public void pin(String code) { pinnedModel = code; }
    public String pinned() { return pinnedModel; }
    public String problem() { return problem; }
    public RuntimeException reject(String reason) {
        problem = reason;
        return new IllegalStateException(reason);
    }

    public void check() {
        if (stopped != null) throw new CancellationException(stopped);
        if (problem != null) throw new IllegalStateException(problem);
    }

    public void stage(String value) { check(); stage.accept(value); }

    // Linearize the launch of a cancellable operation against stop.
    public synchronized <T> T launch(Supplier<T> start, Consumer<T> cancel) {
        check();
        T resource = start.get();
        abort = () -> cancel.accept(resource);
        return resource;
    }

    public synchronized void detach() {
        abort = null;
        if (stopped != null) log.info("trace={} resourceClosedAfterMs={}",
                reservation == null ? "-" : reservation.getTraceId(), (System.nanoTime() - stopAt) / 1_000_000);
    }

    public synchronized void seal() { sealed = true; }

    public synchronized boolean stop(String reason) {
        if (sealed || stopped != null) return false;
        stopped = reason;
        stopAt = System.nanoTime();
        log.info("trace={} localStop={} resourceActive={}",
                reservation == null ? "-" : reservation.getTraceId(), reason, abort != null);
        if (abort != null) abort.run();
        return true;
    }
}
