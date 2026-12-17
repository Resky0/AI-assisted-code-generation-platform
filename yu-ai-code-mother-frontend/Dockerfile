# 构建时读取 .env.production，前端通过 /api 和 /dist 访问同源入口。
FROM node:22-trixie-slim AS build
WORKDIR /build
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY . .
RUN npm run build

# 保持 Nginx 默认入口，Compose 挂载站点配置和只读发布卷。
FROM nginx:stable-alpine
COPY --from=build /build/dist/ /usr/share/nginx/html/
EXPOSE 80
