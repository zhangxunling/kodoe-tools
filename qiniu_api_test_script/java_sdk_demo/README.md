# 七牛 Kodo Java SDK Demo

独立 Java 命令行示例，使用官方 `com.qiniu:qiniu-java-sdk:7.19.0`，面向 Kodo 2019.2 私有化环境。它覆盖 Java SDK 中与对象上传、下载、资源管理相关、且可由本地 CLI 安全演示的功能。

官方文档：<https://developer.qiniu.com/products/kodo/0-java>

## 目录结构

```text
java_sdk_demo/
├── pom.xml
├── README.md
└── src/main/java/example/QiniuKodoCli.java
```

## 运行环境

- Java 8 或更高版本；
- Maven 3.8 或更高版本（仅在构建机需要）；
- 内网运行只需要 JDK 8+ 和已打包的依赖 JAR，不需要访问公网；
- Kodo 2019.2 私有化环境；
- 示例默认 `region=z0`。

## 内网环境部署原则

Java 程序运行时不需要访问 Maven Central、七牛官网或其他公网地址。需要联网的只有“准备依赖”这一步；可在一台能访问公网的构建机完成，然后把完整构建产物或 Maven 离线依赖仓库传入内网。

建议采用以下方式之一：

1. **推荐：外网构建机打包，内网只运行 JAR**；
2. **内网已有 Maven 私服**：在 `pom.xml` 中使用企业 Nexus/Artifactory 地址；
3. **完整 Maven 离线仓库**：把依赖和 Maven 插件缓存一起复制到内网，使用 `--offline` 构建。

## 方案一：外网构建机打包，内网运行

在能访问公网且安装 JDK 8+、Maven 的构建机执行：

```bash
cd java_sdk_demo
mvn -DskipTests package
mkdir -p offline-package/lib
cp target/qiniu-kodo-java-demo-1.0.0.jar offline-package/
cp -r "$HOME/.m2/repository/com/qiniu/qiniu-java-sdk/7.19.0" offline-package/lib/
```

注意：`qiniu-java-sdk` 还依赖 Gson、OkHttp、日志等第三方 JAR。最稳妥的方式是使用 Maven 依赖插件将所有运行时依赖复制出来：

```bash
mvn -DskipTests dependency:copy-dependencies \
  -DincludeScope=runtime \
  -DoutputDirectory=offline-package/lib
cp target/qiniu-kodo-java-demo-1.0.0.jar offline-package/
```

将整个 `offline-package/` 目录通过受控介质传入内网服务器。内网运行：

```bash
cd offline-package
java -cp 'qiniu-kodo-java-demo-1.0.0.jar:lib/*' example.QiniuKodoCli stat images/test.png
```

Linux/macOS 使用冒号 `:` 分隔 classpath；Windows 使用分号 `;`：

```bat
java -cp "qiniu-kodo-java-demo-1.0.0.jar;lib/*" example.QiniuKodoCli stat images/test.png
```

这样运行时不需要 Maven，也不会访问公网。

## 方案二：准备完整 Maven 离线仓库

在外网构建机执行：

```bash
cd java_sdk_demo
mvn -DskipTests dependency:go-offline
mvn -DskipTests package
```

将以下内容连同项目源码复制到内网：

```text
java_sdk_demo/
$HOME/.m2/repository/
```

内网构建时指定离线模式：

```bash
mvn --offline -o -DskipTests package
```

如果提示缺少插件或依赖，说明外网构建机未预下载完整，应重新执行 `dependency:go-offline`，或直接使用方案一的运行时 JAR 包。

## 方案三：使用内网 Maven 私服

若企业已有 Nexus/Artifactory，优先将 `qiniu-java-sdk:7.19.0` 及其传递依赖同步到私服，然后在内网 Maven 的 `settings.xml` 配置私服镜像。不要让内网 Maven 直接配置公网仓库。

示例（地址仅作格式说明）：

```xml
<settings>
  <mirrors>
    <mirror>
      <id>company-nexus</id>
      <mirrorOf>*</mirrorOf>
      <url>https://nexus.intranet.example.com/repository/maven-public/</url>
    </mirror>
  </mirrors>
</settings>
```

## 配置 Kodo 私有化地址

程序访问的是 Kodo 私有化 Endpoint，不是 Maven 或七牛官网地址：

```bash
export QINIU_ACCESS_KEY='your-access-key'
export QINIU_SECRET_KEY='your-secret-key'
export QINIU_BUCKET='your-bucket'
export QINIU_DOMAIN='download.demo.kodo.local'
export QINIU_REGION='z0'

# 以下均为私有化部署的示例域名，必须替换为实际地址
export QINIU_UPLOAD_ENDPOINT='https://up-z0.demo.kodo.local'
export QINIU_RS_ENDPOINT='https://rs.demo.kodo.local'
export QINIU_API_ENDPOINT='https://api.demo.kodo.local'

export QINIU_PRIVATE='false'
export QINIU_SCHEME='https'
export QINIU_URL_EXPIRE_SECONDS='3600'
export QINIU_TOKEN_EXPIRE_SECONDS='3600'
```

如果内网 DNS 无法解析这些域名，应在内网 DNS 配置解析，或按企业规范配置 hosts。不要把公网域名写入私有化配置。`QINIU_DOMAIN` 是 bucket 的下载域名，不是上传或管理域名。

## 编译和命令格式

有 Maven 时：

```bash
cd java_sdk_demo
mvn -q -DskipTests package
mvn -q exec:java -Dexec.args='<command> ...'
```

无 Maven、使用离线运行包时：

```bash
java -cp 'qiniu-kodo-java-demo-1.0.0.jar:lib/*' example.QiniuKodoCli '<command>' '<arg>'
```

## 分片上传协议

当前 Demo 已固定使用 SDK 的 V1 分片上传协议：

```java
configuration.resumableUploadAPIVersion =
        Configuration.ResumableUploadAPIVersion.V1;
```

使用 `upload-resume` 命令执行分片上传：

```bash
java -cp 'qiniu-kodo-java-demo-1.0.0.jar:lib/*' \\
  example.QiniuKodoCli upload-resume ./large-file.zip archives/large-file.zip
```

请确认私有化 Kodo 2019.2 的上传服务支持 V1 分片接口；V1 与 V2 的分片请求协议不同。

## 功能与 SDK 接口

| 命令 | SDK 类 / 方法 | 说明 |
| --- | --- | --- |
| `token [key]` | `Auth.uploadToken()` | 输出上传凭证。 |
| `upload <file> [key]` | `UploadManager.put(String, String, String)` | 上传本地文件。 |
| `upload-text <key> <text>` | `UploadManager.put(byte[], String, String)` | 上传 UTF-8 文本。 |
| `upload-resume <file> [key]` | `FileRecorder`、`UploadManager.put()` | V1 分片上传，保存断点续传记录。 |
| `download-url <key>` | `DownloadUrl.buildURL()` | 生成公开下载 URL 或私有签名 URL。 |
| `download <key> <file>` | `DownloadUrl` | 生成 URL 后下载到本地文件。 |
| `stat <key>` | `BucketManager.stat()` | 查询对象元信息。 |
| `list [prefix] [delimiter]` | `BucketManager.createFileListIterator()` | 按前缀和分隔符列举对象。 |
| `delete <key> --yes` | `BucketManager.delete()` | 删除对象。 |
| `copy <source> <bucket> <target>` | `BucketManager.copy()` | 复制对象。 |
| `move <source> <bucket> <target> --yes` | `BucketManager.move()` | 移动或重命名对象。 |
| `mime <key> <type>` | `BucketManager.changeMime()` | 修改对象 MIME 类型。 |
| `expire <key> <days> --yes` | `BucketManager.deleteAfterDays()` | 设置对象在指定天数后删除。 |
| `fetch <url> <key>` | `BucketManager.fetch()` | 抓取网络资源到 bucket。 |
| `prefetch <key>` | `BucketManager.prefetch()` | 提交镜像预取请求。 |
| `batch stat:<key> [stat:<key> ...] [delete:<key> ...] [--yes]` | `BatchOperations.addStatOps()`、`addDeleteOp()`、`BucketManager.batch()` | 在同一个 `/batch` 请求中混合查询和删除，最多 1000 个操作；包含删除时必须加 `--yes`。 |
| `batch-stat <key...>` | `BatchOperations.addStatOps()`、`BucketManager.batch()` | 批量查询，最多 1000 个 Key。 |
| `batch-delete <key...> --yes` | `BatchOperations.addDeleteOp()`、`BucketManager.batch()` | 批量删除，最多 1000 个 Key。 |

批量请求的 Authorization 会打印到标准错误，格式为 `Authorization: Qiniu <AK>:<签名>`；批量接口使用管理凭证，不是上传用的 `UpToken`。例如：

```bash
java -cp 'qiniu-kodo-java-demo-1.0.0.jar:lib/*' \\
  example.QiniuKodoCli batch \\
  stat:images/a.png stat:images/b.png delete:images/old.png --yes
```

标准错误会显示 `POST /batch` 和本次请求的 `Authorization`，标准输出显示批处理响应。请勿将完整 Authorization 日志提交或发送给他人。

## 私有化兼容性范围

此 CLI 未将空间创建、区域管理、域名绑定、生命周期规则管理、CORS、镜像源配置、事件通知规则、对象存储迁移/解冻等管理面功能直接暴露为命令：这些功能在 Kodo 2019.2 私有化部署中是否启用、请求路径和权限模型可能不同，应使用对应私有化版本的管理 API 或控制台。事件通知回调的旧版接口脚本请参见项目根目录的 `qiniu_kodo_callback_batch.py`。
