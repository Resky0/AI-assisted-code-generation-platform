package com.resky.yuaicodemother.config;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import dev.langchain4j.http.client.spring.restclient.SpringRestClientBuilder;
import org.springframework.web.client.RestClient;

import java.net.URI;

/** 百炼 Flash 用于短分类、命名和直接输出网页，避免思考过程耗尽正文预算。 */
final class FlashModelHttpClient {
    private static final ObjectMapper JSON = new ObjectMapper();

    private FlashModelHttpClient() {
    }

    static SpringRestClientBuilder forModel(String baseUrl, String model) {
        SpringRestClientBuilder client = new SpringRestClientBuilder();
        if (baseUrl == null || model == null || !model.startsWith("deepseek-v4")
                || !model.contains("-flash") || !"dashscope.aliyuncs.com".equalsIgnoreCase(URI.create(baseUrl).getHost())) {
            return client;
        }
        // LangChain4j 1.1 的请求构造器没有 enable_thinking 字段。
        return client.restClientBuilder(RestClient.builder().requestInterceptor((request, body, execution) -> {
            ObjectNode json = (ObjectNode) JSON.readTree(body);
            json.put("enable_thinking", false);
            byte[] payload = JSON.writeValueAsBytes(json);
            request.getHeaders().setContentLength(payload.length);
            return execution.execute(request, payload);
        }));
    }
}
