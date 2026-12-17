# 构建阶段只接收源码、Mapper 和提示词。所有 application*.yml 均留在镜像外。
FROM maven:3-eclipse-temurin-21 AS build
WORKDIR /build
COPY pom.xml ./
COPY src/main/java/ src/main/java/
COPY src/main/resources/mapper/ src/main/resources/mapper/
COPY src/main/resources/prompt/ src/main/resources/prompt/
RUN --mount=type=cache,target=/root/.m2/repository \
    mvn -B -ntp -Dmaven.test.skip=true package && cp target/*.jar /build/app.jar

# 后端运行时仍需 npm 来构建用户生成的 Vue 项目。
FROM node:22-trixie-slim
WORKDIR /app
ENV TZ=Asia/Shanghai \
    SE_OFFLINE=true \
    NPM_CONFIG_AUDIT=false \
    NPM_CONFIG_FUND=false

# 从同一 Debian 仓库安装浏览器和驱动，兼容 WebScreenshotUtils 的固定路径。
RUN apt-get update && apt-get install -y --no-install-recommends \
        openjdk-21-jre-headless chromium chromium-driver fonts-noto-cjk \
        ca-certificates curl tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p src/main/resources/chromedriver-linux64 \
    && ln -s /usr/bin/chromedriver src/main/resources/chromedriver-linux64/chromedriver \
    && test -x src/main/resources/chromedriver-linux64/chromedriver \
    && mkdir -p tmp/code_output tmp/code_deploy tmp/screenshots \
    && chown -R node:node tmp

COPY --from=build /build/app.jar /app/app.jar
USER node
EXPOSE 8123
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
