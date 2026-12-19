package com.resky.yuaicodemother.service.impl;

import com.resky.yuaicodemother.model.entity.App;
import com.resky.yuaicodemother.service.ScreenshotService;
import org.mockito.ArgumentCaptor;
import org.junit.jupiter.api.Test;
import org.springframework.test.util.ReflectionTestUtils;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.doNothing;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.doReturn;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.spy;
import static org.mockito.Mockito.timeout;
import static org.mockito.Mockito.when;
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

    @Test
    void asyncCapturePersistsUploadedCoverForThePublishedApp() {
        ScreenshotService screenshots = mock(ScreenshotService.class);
        ReflectionTestUtils.setField(service, "screenshotService", screenshots);
        ReflectionTestUtils.setField(service, "deployHost", "http://unreachable.invalid/dist/");
        ReflectionTestUtils.setField(service, "screenshotHost", "http://frontend/dist/");
        String cover = "https://mock.invalid/cover.png";
        when(screenshots.generateAndUploadScreenshot("http://frontend/dist/AbC123/")).thenReturn(cover);
        doReturn(true).when(service).updateById(any(App.class));

        assertEquals("http://unreachable.invalid/dist/AbC123/", service.startCoverCapture(42L, "AbC123"));
        ArgumentCaptor<App> update = ArgumentCaptor.forClass(App.class);
        verify(service, timeout(3000)).updateById(update.capture());
        assertEquals(42L, update.getValue().getId());
        assertEquals(cover, update.getValue().getCover());
    }
}
