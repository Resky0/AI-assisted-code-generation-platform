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

@Configuration
@ConfigurationProperties(prefix = "langchain4j.open-ai.reasoning-streaming-chat-model")
@Data
public class ReasoningStreamingChatModelConfig {

    @jakarta.annotation.Resource
    private FreeModelClient freeModelClient;

    private String baseUrl;

    private String apiKey;

    private String modelName;

    private Integer maxTokens;

    private Double temperature;

    private Boolean logRequests = false;

    private Boolean logResponses = false;

    @Bean
    @Scope("prototype")
    public StreamingChatModel reasoningStreamingChatModelPrototype() {
        return OpenAiStreamingChatModel.builder()
                .httpClientBuilder(freeModelClient.forScene(Scene.VUE))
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
