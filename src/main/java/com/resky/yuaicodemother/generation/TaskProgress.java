package com.resky.yuaicodemother.generation;

import org.springframework.http.codec.ServerSentEvent;
import reactor.core.publisher.Flux;

import java.time.Duration;
import java.util.ArrayDeque;
import java.util.List;
import java.util.concurrent.atomic.AtomicLong;

/** A bounded journal shared by all readers. Slow clients recover with a replacement snapshot. */
public final class TaskProgress {
    public record View(String taskId, long seq, String phase, String content, String reason, boolean terminal) {}
    private final String id;
    private final ArrayDeque<View> recent = new ArrayDeque<>();
    private final StringBuilder text = new StringBuilder();
    private long seq;
    private String phase = "STARTING";
    private String reason;
    private boolean terminal;

    TaskProgress(String id) { this.id = id; }

    synchronized View snapshot() { return new View(id, seq, phase, text.toString(), reason, terminal); }

    synchronized void append(String delta, String next) {
        if (terminal) return;
        if (next != null) phase = next;
        if (text.length() + delta.length() > 2_000_000) throw GenerationRun.current().reject("生成结果超过保存上限");
        text.append(delta);
        recent.addLast(new View(id, ++seq, phase, delta, null, false));
        if (recent.size() > 256) recent.removeFirst();
    }

    synchronized View finish(String state, String message) {
        if (!terminal) {
            phase = state;
            reason = message;
            terminal = true;
            seq++;
        }
        return snapshot();
    }

    static ServerSentEvent<View> event(String name, View value) {
        return ServerSentEvent.<View>builder(value).event(name).id(Long.toString(value.seq())).build();
    }

    synchronized List<ServerSentEvent<View>> after(long cursor) {
        if (terminal) return List.of(event("terminal", snapshot()));
        if (cursor < seq - recent.size() || cursor > seq) return List.of(event("snapshot", snapshot()));
        return recent.stream().filter(v -> v.seq() > cursor).map(v -> event("delta", v)).toList();
    }

    Flux<ServerSentEvent<View>> subscribe(long last) {
        return Flux.defer(() -> {
            AtomicLong cursor = new AtomicLong(last);
            return Flux.interval(Duration.ZERO, Duration.ofMillis(150))
                    .onBackpressureDrop()
                    .concatMapIterable(tick -> {
                        var events = after(cursor.get());
                        if (events.isEmpty() && tick % 80 == 79) {
                            return List.of(ServerSentEvent.<View>builder().comment("heartbeat").build());
                        }
                        return events;
                    })
                    .doOnNext(e -> { if (e.data() != null) cursor.set(e.data().seq()); })
                    .takeUntil(e -> "terminal".equals(e.event()));
        });
    }
}
