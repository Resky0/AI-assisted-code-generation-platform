package com.resky.yuaicodemother.service.impl;

import org.junit.jupiter.api.Test;
import org.springframework.test.util.ReflectionTestUtils;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.doNothing;
import static org.mockito.Mockito.spy;
import static org.mockito.Mockito.verify;

class AppCoverAddressTest {
    private final AppServiceImpl service = spy(new AppServiceImpl());

    @Test
    void dockerUsesInternalNginxButReturnsTheExternalUrl() {
        ReflectionTestUtils.setField(service, "deployHost", "http://127.0.0.1:8080/dist");
        ReflectionTestUtils.setField(service, "screenshotHost", "http://frontend/dist");
        doNothing().when(service).generateAppScreenshotAsync(anyLong(), anyString());

        assertEquals("http://127.0.0.1:8080/dist/AbC123/", service.startCoverCapture(1L, "AbC123"));
        verify(service).generateAppScreenshotAsync(1L, "http://frontend/dist/AbC123/");
    }

    @Test
    void standaloneFallsBackToPublicUrlWithoutDuplicateSlash() {
        ReflectionTestUtils.setField(service, "deployHost", "https://example.com/dist/");
        doNothing().when(service).generateAppScreenshotAsync(anyLong(), anyString());

        assertEquals("https://example.com/dist/AbC123/", service.startCoverCapture(1L, "AbC123"));
        verify(service).generateAppScreenshotAsync(1L, "https://example.com/dist/AbC123/");
    }
}
