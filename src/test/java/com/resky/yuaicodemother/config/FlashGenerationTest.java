package com.resky.yuaicodemother.config;

import dev.langchain4j.model.chat.StreamingChatModel;
import dev.langchain4j.model.chat.request.ChatRequest;
import dev.langchain4j.model.chat.response.ChatResponse;
import dev.langchain4j.model.chat.response.StreamingChatResponseHandler;
import dev.langchain4j.model.openai.OpenAiStreamingResponseBuilder;
import dev.langchain4j.model.openai.internal.chat.ChatCompletionResponse;
import dev.langchain4j.model.openai.internal.shared.Usage;
import dev.langchain4j.model.output.FinishReason;
import dev.langchain4j.model.output.TokenUsage;
import dev.langchain4j.service.AiServices;
import dev.langchain4j.service.IncompleteStreamException;
import dev.langchain4j.service.TokenStream;
import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;
import org.springframework.test.web.client.MockRestServiceServer;

import java.util.concurrent.atomic.AtomicReference;

import static dev.langchain4j.data.message.AiMessage.from;
import static org.junit.jupiter.api.Assertions.*;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.content;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

class FlashGenerationTest {
    interface Generator {
        TokenStream generate(String prompt);
    }

    @Test
    void flashRequestsDisableThinkingWithoutChangingOtherProviders() {
        var client = FlashModelHttpClient.forModel("https://dashscope.aliyuncs.com/compatible-mode/v1", "deepseek-v4.1-flash-1017");
        var builder = client.restClientBuilder();
        var server = MockRestServiceServer.bindTo(builder).build();
        server.expect(content().json("{\"stream\":true,\"enable_thinking\":false,\"max_tokens\":8192}"))
                .andRespond(withSuccess());
        builder.build().post().uri("https://example.invalid/chat/completions")
                .contentType(MediaType.APPLICATION_JSON).body("{\"stream\":true,\"max_tokens\":8192}")
                .retrieve().toBodilessEntity();
        server.verify();
        assertNull(FlashModelHttpClient.forModel("https://api.deepseek.com", "deepseek-v4.1-flash-1017").restClientBuilder());
        assertNull(FlashModelHttpClient.forModel("https://dashscope.aliyuncs.com", "deepseek-v4-pro").restClientBuilder());
    }

    @Test
    void emptyStreamRetainsUsageAndDoesNotReportSuccess() {
        var builder = new OpenAiStreamingResponseBuilder();
        builder.append(ChatCompletionResponse.builder().usage(Usage.builder()
                .promptTokens(10).completionTokens(25).totalTokens(35).build()).build());
        verifyIncomplete(builder.build());
    }

    @Test
    void lengthLimitRejectsPartialHtmlEvenAfterVisibleOutput() {
        verifyIncomplete(ChatResponse.builder().aiMessage(from("<html>")).finishReason(FinishReason.LENGTH)
                .tokenUsage(new TokenUsage(10, 25)).build());
    }

    private void verifyIncomplete(ChatResponse response) {
        var model = new StreamingChatModel() {
            @Override
            public void doChat(ChatRequest request, StreamingChatResponseHandler handler) {
                handler.onCompleteResponse(response);
            }
        };
        Generator generator = AiServices.builder(Generator.class).streamingChatModel(model).build();
        var result = new AtomicReference<ChatResponse>();
        var error = new AtomicReference<Throwable>();
        var tokens = new AtomicReference<TokenUsage>();
        generator.generate("demo").onPartialResponse(ignored -> {})
                .onRoundUsage((usage, round) -> tokens.set(usage))
                .onCompleteResponse(result::set).onError(error::set).start();
        assertInstanceOf(IncompleteStreamException.class, error.get());
        assertNull(result.get());
        assertEquals(35, tokens.get().totalTokenCount());
    }
}
