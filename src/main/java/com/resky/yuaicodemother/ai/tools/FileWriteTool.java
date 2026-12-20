package com.resky.yuaicodemother.ai.tools;

import com.resky.yuaicodemother.generation.GenerationRun;
import cn.hutool.core.io.FileUtil;
import cn.hutool.json.JSONObject;
import com.resky.yuaicodemother.constant.AppConstant;
import com.resky.yuaicodemother.config.AiCostControlProperties;
import dev.langchain4j.agent.tool.P;
import dev.langchain4j.agent.tool.Tool;
import dev.langchain4j.agent.tool.ToolMemoryId;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Component;
import jakarta.annotation.Resource;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardOpenOption;

/**
 * 文件写入工具
 * 支持 AI 通过工具调用的方式写入文件
 */
@Slf4j
@Component
public class FileWriteTool extends BaseTool {

    @Resource
    private AiCostControlProperties costControlProperties;

    @Tool("写入文件到指定路径")
    public String writeFile(
            @P("文件的相对路径")
            String relativeFilePath,
            @P("要写入文件的内容")
            String content,
            @ToolMemoryId Long appId
    ) {
        try {
            Path path = Paths.get(relativeFilePath);
            if (!path.isAbsolute()) {
                // 相对路径处理，创建基于 appId 的项目目录
                String projectDirName = "vue_project_" + appId;
                Path projectRoot = Paths.get(AppConstant.CODE_OUTPUT_ROOT_DIR, projectDirName);
                path = projectRoot.resolve(relativeFilePath).normalize();
                if (!path.startsWith(projectRoot.normalize())) {
                    return "File path is outside the project directory";
                }
                if (!Files.exists(path) && Files.exists(projectRoot)) {
                    try (var files = Files.walk(projectRoot)) {
                        long fileCount = files.filter(Files::isRegularFile).count();
                        if (fileCount >= costControlProperties.getMaxGeneratedFiles()) {
                            return "File limit reached: at most " + costControlProperties.getMaxGeneratedFiles() + " files";
                        }
                    }
                }
            }
            // 创建父目录（如果不存在）
            Path parentDir = path.getParent();
            if (parentDir != null) {
                GenerationRun.checkpoint();
                Files.createDirectories(parentDir);
            }
            // 写入文件内容
            GenerationRun.checkpoint();
            Files.write(path, content.getBytes(),
                    StandardOpenOption.CREATE,
                    StandardOpenOption.TRUNCATE_EXISTING);
            // 注意要返回相对路径，不能让 AI 把文件绝对路径返回给用户
            return "文件写入成功: " + relativeFilePath;
        } catch (IOException e) {
            String errorMessage = "文件写入失败: " + relativeFilePath + ", 错误: " + e.getMessage();
            log.error("Tool failed type={}", e.getClass().getSimpleName());
            return errorMessage;
        }
    }

    @Override
    public String getToolName() {
        return "writeFile";
    }

    @Override
    public String getDisplayName() {
        return "写入文件";
    }

    @Override
    public String generateToolExecutedResult(JSONObject arguments) {
        String relativeFilePath = arguments.getStr("relativeFilePath");
        String suffix = FileUtil.getSuffix(relativeFilePath);
        String content = arguments.getStr("content");
        return String.format("""
                [工具调用] %s %s
                ```%s
                %s
                ```
                """, getDisplayName(), relativeFilePath, suffix, content);
    }


}
