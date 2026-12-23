# 封面回写验证

在 Java 21 下运行 `mvn -Dtest=AppCoverAddressTest test` 验证地址选择及异步回写。

## HTML 和 Vue 联合验证

[Compose integration](../.github/workflows/ci.yml) 使用[联合探针](../.github/ci/cd_smoke.py)从已验证的后端镜像提取 JAR，用 JDK 21 编译只读夹具。在第二套内部网络和空卷中，夹具代替普通后端监听 8123，前端代理须能访问该服务。两种应用的预览与发布内容、真实截图和模拟上传回写都必须通过。

以下为隔离环境中的手工调试方法。手工构建结果不能替代 CI 原件证据。在仓库根目录编译测试入口。

```sh
mvn -B -ntp -DskipTests package
mkdir -p target/fixture-libs target/fixture
(cd target/fixture-libs && jar xf ../*.jar BOOT-INF/lib)
javac -encoding UTF-8 -proc:none -cp "target/classes:target/fixture-libs/BOOT-INF/lib/*" -d target/fixture src/it/java/com/resky/yuaicodemother/generation/ContainerSmoke.java
```

`ContainerSmoke` 是手工集成测试入口，**只能在独立项目、空测试卷和禁止外网的 Docker 网络上运行**。它会在测试库写入应用并执行模拟模型返回的最小 npm 构建脚本。不要加载生产环境文件。使用 mock 作为 AI_API_KEY、COS_SECRET_ID 和 COS_SECRET_KEY，PUBLIC_ORIGIN 采用 http://unreachable.invalid。提供独立测试密码，空白名单，启动 MySQL、Redis、前后端，确保内部服务名 frontend 可用。将 target/fixture 只读挂载至一次性后端容器的 /fixture，设置 P0_SMOKE=isolated，覆盖容器入口为以下命令。

```sh
java -Dloader.path=/fixture \
  -Dloader.main=com.resky.yuaicodemother.generation.ContainerSmoke \
  -cp /app/app.jar org.springframework.boot.loader.launch.PropertiesLauncher
```

预期 HTML 和 Vue 两项都报告 PASS。该测试覆盖流、工具、最小构建、发布、真实浏览器截图及封面字段回写，不验证外部对象存储授权或模型真实余额。
