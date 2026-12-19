package com.resky.yuaicodemother.config;

import com.resky.yuaicodemother.generation.FreeModelClient;
import com.resky.yuaicodemother.generation.FreeModels.Scene;
import dev.langchain4j.model.chat.StreamingChatModel;
import dev.langchain4j.model.openai.OpenAiStreamingChatModel;
import lombok.Data;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Scope;

import java.time.Duration;

@Configuration
@ConfigurationProperties(prefix = "langchain4j.open-ai.streaming-chat-model")
@Data
public class StreamingChatModelConfig {

    @jakarta.annotation.Resource
    private FreeModelClient freeModelClient;

    private String baseUrl;

    private String apiKey;

    private String modelName;

    private Integer maxTokens;

    private Duration timeout = Duration.ofSeconds(60);

    private Double temperature;

    private boolean logRequests;

    private boolean logResponses;

    @Bean
    @Scope("prototype")
    public StreamingChatModel streamingChatModelPrototype() {
        return forScene(Scene.HTML);
    }

    public StreamingChatModel forScene(Scene scene) {
        return OpenAiStreamingChatModel.builder()
                .httpClientBuilder(freeModelClient.forScene(scene))
                .timeout(timeout)
                .apiKey(apiKey)
                .baseUrl(baseUrl)
                .modelName(modelName)
                .maxTokens(Math.min(maxTokens == null ? 8192 : maxTokens, 8192))
                .temperature(temperature)
                .logRequests(false)
                .logResponses(false)
                .build();
    }
}
