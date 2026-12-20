package com.resky.yuaicodemother.generation;

import com.resky.yuaicodemother.common.BaseResponse;
import com.resky.yuaicodemother.common.ResultUtils;
import com.resky.yuaicodemother.generation.TaskProgress.View;
import com.resky.yuaicodemother.ratelimiter.annotation.RateLimit;
import com.resky.yuaicodemother.ratelimiter.enums.RateLimitType;
import com.resky.yuaicodemother.service.UserService;
import com.resky.yuaicodemother.utils.ClientIpUtils;
import jakarta.servlet.http.HttpServletRequest;
import lombok.RequiredArgsConstructor;
import org.springframework.http.MediaType;
import org.springframework.http.codec.ServerSentEvent;
import org.springframework.web.bind.annotation.*;
import reactor.core.publisher.Flux;

@RestController
@RequiredArgsConstructor
@RequestMapping("/app/{appId}/tasks")
public class GenerationController {
    private final GenerationTasks tasks;
    private final UserService users;

    public record Create(String requestKey, String message) {}

    @PostMapping
    @RateLimit(limitType = RateLimitType.USER, rate = 5, rateInterval = 60, message = "AI 对话请求过于频繁，请稍后再试")
    public BaseResponse<View> create(@PathVariable long appId, @RequestBody Create body, HttpServletRequest request) {
        return ResultUtils.success(tasks.start(appId, body.requestKey(), body.message(),
                users.getLoginUser(request), ClientIpUtils.getClientIp(request)));
    }

    @GetMapping("/latest")
    public BaseResponse<View> latest(@PathVariable long appId, HttpServletRequest request) {
        return ResultUtils.success(tasks.latest(appId, users.getLoginUser(request)));
    }

    @GetMapping(value = "/{id}/events", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public Flux<ServerSentEvent<View>> events(@PathVariable long appId, @PathVariable String id,
            @RequestHeader(value = "Last-Event-ID", required = false) Long last,
            @RequestParam(defaultValue = "-1") long after, HttpServletRequest request) {
        return tasks.events(appId, id, users.getLoginUser(request), last == null ? after : last);
    }

    @PostMapping("/{id}/stop")
    public BaseResponse<View> stop(@PathVariable long appId, @PathVariable String id, HttpServletRequest request) {
        return ResultUtils.success(tasks.stop(appId, id, users.getLoginUser(request)));
    }
}
