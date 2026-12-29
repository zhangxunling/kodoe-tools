package example;

import com.google.gson.Gson;
import com.qiniu.common.QiniuException;
import com.qiniu.http.Response;
import com.qiniu.storage.BucketManager;
import com.qiniu.storage.Configuration;
import com.qiniu.storage.DownloadUrl;
import com.qiniu.storage.Region;
import com.qiniu.storage.UploadManager;
import com.qiniu.storage.model.DefaultPutRet;
import com.qiniu.storage.model.FetchRet;
import com.qiniu.storage.model.FileInfo;
import com.qiniu.storage.persistent.FileRecorder;
import com.qiniu.util.Auth;
import com.qiniu.util.StringMap;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;

/**
 * 适用于 Kodo 2019.2 私有化环境的 Java SDK 命令行示例。
 * 覆盖上传、下载、资源查询、列表和常用资源管理接口。
 */
public final class QiniuKodoCli {
    private static final Gson GSON = new Gson();

    private QiniuKodoCli() {
    }

    public static void main(String[] args) throws Exception {
        if (args.length == 0) {
            printUsage();
            return;
        }
        Config config = Config.fromEnvironment();
        Configuration configuration = createConfiguration(config);
        Auth auth = Auth.create(config.accessKey, config.secretKey);
        UploadManager uploadManager = new UploadManager(configuration);
        BucketManager bucketManager = new BucketManager(auth, configuration);

        String command = args[0];
        switch (command) {
            case "token":
                printUploadToken(auth, config, args);
                break;
            case "upload":
                requireArgs(args, 2, "upload <local-file> [object-key]");
                uploadFile(config, auth, uploadManager, args[1], optional(args, 2));
                break;
            case "upload-text":
                requireArgs(args, 3, "upload-text <object-key> <text>");
                uploadBytes(config, auth, uploadManager, args[1], args[2].getBytes(StandardCharsets.UTF_8));
                break;
            case "upload-resume":
                requireArgs(args, 2, "upload-resume <local-file> [object-key]");
                uploadResumable(config, auth, configuration, args[1], optional(args, 2));
                break;
            case "download-url":
                requireArgs(args, 2, "download-url <object-key>");
                System.out.println(buildDownloadUrl(config, auth, args[1]));
                break;
            case "download":
                requireArgs(args, 3, "download <object-key> <output-file>");
                download(config, auth, args[1], args[2]);
                break;
            case "stat":
                requireArgs(args, 2, "stat <object-key>");
                stat(bucketManager, config.bucket, args[1]);
                break;
            case "list":
                list(bucketManager, config.bucket, optional(args, 1), optional(args, 2));
                break;
            case "delete":
                requireArgs(args, 2, "delete <object-key>");
                requireConfirmation(args);
                delete(bucketManager, config.bucket, args[1]);
                break;
            case "copy":
                requireArgs(args, 4, "copy <source-key> <target-bucket> <target-key>");
                copy(bucketManager, config.bucket, args[1], args[2], args[3]);
                break;
            case "move":
                requireArgs(args, 4, "move <source-key> <target-bucket> <target-key>");
                requireConfirmation(args);
                move(bucketManager, config.bucket, args[1], args[2], args[3]);
                break;
            case "mime":
                requireArgs(args, 3, "mime <object-key> <mime-type>");
                changeMime(bucketManager, config.bucket, args[1], args[2]);
                break;
            case "expire":
                requireArgs(args, 3, "expire <object-key> <days>");
                requireConfirmation(args);
                setExpiration(bucketManager, config.bucket, args[1], args[2]);
                break;
            case "fetch":
                requireArgs(args, 3, "fetch <source-url> <object-key>");
                fetch(bucketManager, config.bucket, args[1], args[2]);
                break;
            case "prefetch":
                requireArgs(args, 2, "prefetch <object-key>");
                prefetch(bucketManager, config.bucket, args[1]);
                break;
            case "batch-stat":
                requireArgs(args, 2, "batch-stat <object-key> [object-key ...]");
                batchStat(auth, config, bucketManager, config.bucket, slice(args, 1));
                break;
            case "batch-delete":
                requireArgs(args, 2, "batch-delete <object-key> [object-key ...] --yes");
                requireConfirmation(args);
                batchDelete(auth, config, bucketManager, config.bucket, sliceWithoutYes(args, 1));
                break;
            case "batch":
                requireArgs(args, 2, "batch stat:<key> delete:<key> [stat:<key> ...] --yes");
                batchMixed(auth, config, bucketManager, config.bucket, sliceWithoutYes(args, 1), hasConfirmation(args));
                break;
            default:
                printUsage();
                throw new IllegalArgumentException("未知操作: " + command);
        }
    }

    private static Configuration createConfiguration(Config config) {
        Region region = new Region.Builder()
                .region(config.region)
                .srcUpHost(config.uploadEndpoint)
                .accUpHost(config.uploadEndpoint)
                .rsHost(config.rsEndpoint)
                .rsfHost(config.rsEndpoint)
                .apiHost(config.apiEndpoint)
                .build();
        Configuration configuration = Configuration.create(region);
        configuration.resumableUploadAPIVersion = Configuration.ResumableUploadAPIVersion.V1;
        configuration.useHttpsDomains = config.https;
        return configuration;
    }

    private static void printUploadToken(Auth auth, Config config, String[] args) {
        String key = optional(args, 1);
        System.out.println(uploadToken(auth, config, key));
    }

    private static String uploadToken(Auth auth, Config config, String key) {
        StringMap policy = new StringMap()
                .putNotNull("saveKey", key)
                .put("insertOnly", 1);
        return auth.uploadToken(config.bucket, key, config.tokenExpireSeconds, policy);
    }

    private static void uploadFile(Config config, Auth auth, UploadManager manager, String localFile,
                                   String objectKey) throws IOException {
        Path path = requireRegularFile(localFile);
        String key = emptyToNull(objectKey);
        try {
            Response response = manager.put(path.toString(), key, uploadToken(auth, config, key));
            printPutResult(response);
        } catch (QiniuException e) {
            throw qiniuFailure("上传失败", e);
        }
    }

    private static void uploadBytes(Config config, Auth auth, UploadManager manager, String key,
                                    byte[] bytes) {
        try {
            Response response = manager.put(bytes, key, uploadToken(auth, config, key));
            printPutResult(response);
        } catch (QiniuException e) {
            throw qiniuFailure("字节数组上传失败", e);
        }
    }

    private static void uploadResumable(Config config, Auth auth, Configuration configuration,
                                        String localFile, String objectKey) throws IOException {
        Path path = requireRegularFile(localFile);
        String recorderDirectory = Paths.get(System.getProperty("java.io.tmpdir"),
                "qiniu-upload-records", config.bucket).toString();
        try {
            UploadManager manager = new UploadManager(configuration, new FileRecorder(recorderDirectory));
            String key = emptyToNull(objectKey);
            Response response = manager.put(path.toString(), key, uploadToken(auth, config, key));
            printPutResult(response);
            System.out.println("断点续传记录目录: " + recorderDirectory);
        } catch (QiniuException e) {
            throw qiniuFailure("断点续传上传失败", e);
        }
    }

    private static void printPutResult(Response response) throws QiniuException {
        DefaultPutRet result = GSON.fromJson(response.bodyString(), DefaultPutRet.class);
        System.out.println("上传成功");
        System.out.println("key: " + result.key);
        System.out.println("hash: " + result.hash);
    }

    private static String buildDownloadUrl(Config config, Auth auth, String objectKey) throws QiniuException {
        String domain = stripScheme(config.domain);
        DownloadUrl url = new DownloadUrl(domain, config.https, objectKey);
        if (!config.privateBucket) {
            return url.buildURL();
        }
        return url.buildURL(auth, System.currentTimeMillis() / 1000 + config.urlExpireSeconds);
    }

    private static void download(Config config, Auth auth, String objectKey, String outputFile)
            throws IOException {
        java.net.HttpURLConnection connection =
                (java.net.HttpURLConnection) new java.net.URL(buildDownloadUrl(config, auth, objectKey))
                        .openConnection();
        connection.setRequestMethod("GET");
        connection.setConnectTimeout(30000);
        connection.setReadTimeout(120000);
        int status = connection.getResponseCode();
        if (status < 200 || status >= 300) {
            throw new IOException("下载失败，HTTP 状态码: " + status);
        }
        Path output = Paths.get(outputFile);
        Path parent = output.getParent();
        if (parent != null) {
            Files.createDirectories(parent);
        }
        try (java.io.InputStream input = connection.getInputStream();
             java.io.OutputStream stream = Files.newOutputStream(output)) {
            byte[] buffer = new byte[8192];
            for (int count; (count = input.read(buffer)) != -1;) {
                stream.write(buffer, 0, count);
            }
        } finally {
            connection.disconnect();
        }
        System.out.println("下载成功: " + output);
    }

    private static void stat(BucketManager manager, String bucket, String key) {
        try {
            printFileInfo(manager.stat(bucket, key));
        } catch (QiniuException e) {
            throw qiniuFailure("查询失败", e);
        }
    }

    private static void list(BucketManager manager, String bucket, String prefix, String delimiter) {
        try {
            BucketManager.FileListIterator iterator = manager.createFileListIterator(
                    bucket, prefix == null ? "" : prefix, 1000, delimiter == null ? "" : delimiter);
            while (iterator.hasNext()) {
                for (FileInfo item : iterator.next()) {
                    printFileInfo(item);
                }
            }
        } catch (java.util.NoSuchElementException e) {
            throw new RuntimeException("列举文件失败：响应分页异常", e);
        }
    }

    private static void printFileInfo(FileInfo info) {
        System.out.println("key: " + info.key);
        System.out.println("hash: " + info.hash);
        System.out.println("size: " + info.fsize);
        System.out.println("mimeType: " + info.mimeType);
        System.out.println("putTime: " + info.putTime);
        System.out.println("status: " + info.status);
        System.out.println();
    }

    private static void delete(BucketManager manager, String bucket, String key) {
        try {
            manager.delete(bucket, key);
            System.out.println("删除成功: " + key);
        } catch (QiniuException e) {
            throw qiniuFailure("删除失败", e);
        }
    }

    private static void copy(BucketManager manager, String bucket, String sourceKey,
                             String targetBucket, String targetKey) {
        try {
            manager.copy(bucket, sourceKey, targetBucket, targetKey);
            System.out.println("复制成功: " + sourceKey + " -> " + targetBucket + ":" + targetKey);
        } catch (QiniuException e) {
            throw qiniuFailure("复制失败", e);
        }
    }

    private static void move(BucketManager manager, String bucket, String sourceKey,
                             String targetBucket, String targetKey) {
        try {
            manager.move(bucket, sourceKey, targetBucket, targetKey);
            System.out.println("移动成功: " + sourceKey + " -> " + targetBucket + ":" + targetKey);
        } catch (QiniuException e) {
            throw qiniuFailure("移动失败", e);
        }
    }

    private static void changeMime(BucketManager manager, String bucket, String key, String mimeType) {
        try {
            manager.changeMime(bucket, key, mimeType);
            System.out.println("MIME 类型已更新: " + key + " -> " + mimeType);
        } catch (QiniuException e) {
            throw qiniuFailure("修改 MIME 类型失败", e);
        }
    }

    private static void setExpiration(BucketManager manager, String bucket, String key, String daysText) {
        try {
            int days = Integer.parseInt(daysText);
            if (days < 0) {
                throw new IllegalArgumentException("days 必须大于等于 0。");
            }
            manager.deleteAfterDays(bucket, key, days);
            System.out.println("生命周期已更新: " + key + "，" + days + " 天后删除。");
        } catch (NumberFormatException e) {
            throw new IllegalArgumentException("days 必须是整数。", e);
        } catch (QiniuException e) {
            throw qiniuFailure("设置文件生命周期失败", e);
        }
    }

    private static void fetch(BucketManager manager, String bucket, String sourceUrl, String key) {
        try {
            FetchRet result = manager.fetch(sourceUrl, bucket, key);
            System.out.println("抓取成功");
            System.out.println("key: " + result.key);
            System.out.println("hash: " + result.hash);
            System.out.println("size: " + result.fsize);
            System.out.println("mimeType: " + result.mimeType);
        } catch (QiniuException e) {
            throw qiniuFailure("抓取网络资源失败", e);
        }
    }

    private static void prefetch(BucketManager manager, String bucket, String key) {
        try {
            manager.prefetch(bucket, key);
            System.out.println("镜像预取请求已提交: " + key);
        } catch (QiniuException e) {
            throw qiniuFailure("镜像预取失败", e);
        }
    }

    private static void batchStat(Auth auth, Config config, BucketManager manager, String bucket, String[] keys) {
        requireBatchLimit(keys);
        BucketManager.BatchOperations operations = new BucketManager.BatchOperations();
        operations.addStatOps(bucket, keys);
        executeBatch(auth, config, manager, operations, "批量查询失败");
    }

    private static void batchDelete(Auth auth, Config config, BucketManager manager, String bucket, String[] keys) {
        requireBatchLimit(keys);
        BucketManager.BatchOperations operations = new BucketManager.BatchOperations();
        operations.addDeleteOp(bucket, keys);
        executeBatch(auth, config, manager, operations, "批量删除失败");
    }

    private static void batchMixed(Auth auth, Config config, BucketManager manager, String bucket,
                                   String[] specs, boolean confirmed) {
        BucketManager.BatchOperations operations = new BucketManager.BatchOperations();
        int count = 0;
        boolean mutating = false;
        for (String spec : specs) {
            int separator = spec.indexOf(':');
            if (separator <= 0 || separator == spec.length() - 1) {
                throw new IllegalArgumentException("批量操作格式错误，应为 stat:key 或 delete:key: " + spec);
            }
            String op = spec.substring(0, separator).toLowerCase();
            String value = spec.substring(separator + 1);
            if ("stat".equals(op)) {
                operations.addStatOps(bucket, value);
            } else if ("delete".equals(op)) {
                operations.addDeleteOp(bucket, value);
                mutating = true;
            } else {
                throw new IllegalArgumentException("不支持的 batch 操作: " + op + "，支持 stat/delete");
            }
            count++;
        }
        if (count == 0 || count > 1000) {
            throw new IllegalArgumentException("batch 一次必须提供 1 到 1000 个操作");
        }
        if (mutating && !confirmed) {
            throw new IllegalArgumentException("batch 包含变更操作；请在命令末尾追加 --yes");
        }
        executeBatch(auth, config, manager, operations, "批量操作失败");
    }

    private static void executeBatch(Auth auth, Config config, BucketManager manager,
                                     BucketManager.BatchOperations operations, String action) {
        try {
            String path = "/batch";
            String authorization = auth.authorization(config.rsEndpoint + path).get("Authorization").toString();
            String batchBody = new String(operations.toBody(), StandardCharsets.UTF_8);
            System.err.println("POST " + path + "\\nAuthorization: " + authorization
                    + "\\nBatch body: " + batchBody);
            printBatchResponse(manager.batch(operations));
        } catch (QiniuException e) {
            throw qiniuFailure(action, e);
        }
    }

    private static void printBatchResponse(Response response) throws QiniuException {
        System.out.println(response.bodyString());
    }

    private static void requireBatchLimit(String[] keys) {
        if (keys.length == 0 || keys.length > 1000) {
            throw new IllegalArgumentException("批量操作一次必须提供 1 到 1000 个对象 Key。");
        }
    }

    private static boolean hasConfirmation(String[] args) {
        for (String value : args) {
            if ("--yes".equals(value)) {
                return true;
            }
        }
        return false;
    }

    private static void requireConfirmation(String[] args) {
        for (String value : args) {
            if ("--yes".equals(value)) {
                return;
            }
        }
        throw new IllegalArgumentException("这是变更操作；请在命令末尾追加 --yes。 ");
    }

    private static Path requireRegularFile(String value) throws IOException {
        Path path = Paths.get(value);
        if (!Files.isRegularFile(path)) {
            throw new IOException("本地文件不存在或不是普通文件: " + value);
        }
        return path;
    }

    private static String optional(String[] values, int index) {
        return values.length > index && !"--yes".equals(values[index]) ? values[index] : null;
    }

    private static String[] slice(String[] values, int from) {
        String[] output = new String[values.length - from];
        System.arraycopy(values, from, output, 0, output.length);
        return output;
    }

    private static String[] sliceWithoutYes(String[] values, int from) {
        int count = 0;
        for (int i = from; i < values.length; i++) {
            if (!"--yes".equals(values[i])) {
                count++;
            }
        }
        String[] output = new String[count];
        int index = 0;
        for (int i = from; i < values.length; i++) {
            if (!"--yes".equals(values[i])) {
                output[index++] = values[i];
            }
        }
        return output;
    }

    private static String emptyToNull(String value) {
        return value == null || value.isEmpty() ? null : value;
    }

    private static String stripScheme(String domain) {
        if (domain.startsWith("http://") || domain.startsWith("https://")) {
            return domain.substring(domain.indexOf("://") + 3);
        }
        return domain;
    }

    private static Region regionFrom(String value) {
        if (value == null || value.isEmpty() || "z0".equalsIgnoreCase(value)
                || "huadong".equalsIgnoreCase(value)) {
            return Region.region0();
        }
        if ("z1".equalsIgnoreCase(value) || "huabei".equalsIgnoreCase(value)) {
            return Region.region1();
        }
        if ("z2".equalsIgnoreCase(value) || "huanan".equalsIgnoreCase(value)) {
            return Region.region2();
        }
        if ("na0".equalsIgnoreCase(value) || "beimei".equalsIgnoreCase(value)) {
            return Region.regionNa0();
        }
        if ("as0".equalsIgnoreCase(value) || "xinjiapo".equalsIgnoreCase(value)) {
            return Region.regionAs0();
        }
        throw new IllegalArgumentException("不支持的 QINIU_REGION: " + value);
    }

    private static RuntimeException qiniuFailure(String action, QiniuException e) {
        String detail = e.response == null ? e.getMessage() : "HTTP " + e.code() + "，" + e.response;
        return new RuntimeException(action + ": " + detail, e);
    }

    private static void requireArgs(String[] args, int count, String usage) {
        if (args.length < count) {
            throw new IllegalArgumentException("用法: " + usage);
        }
    }

    private static void printUsage() {
        System.out.println("用法: mvn -q exec:java -Dexec.args='<command> ...'");
        System.out.println("上传: token [key] | upload <file> [key] | upload-text <key> <text> | upload-resume <file> [key]");
        System.out.println("下载: download-url <key> | download <key> <output-file>");
        System.out.println("资源: stat <key> | list [prefix] [delimiter] | copy <source-key> <target-bucket> <target-key>");
        System.out.println("变更: delete <key> --yes | move <source-key> <target-bucket> <target-key> --yes");
        System.out.println("      mime <key> <mime-type> | expire <key> <days> --yes");
        System.out.println("其他: fetch <source-url> <key> | prefetch <key>");
        System.out.println("批量: batch stat:<key> [stat:<key> ...] [delete:<key> ...] [--yes]");
        System.out.println("      batch-stat <key...> | batch-delete <key...> --yes");
    }

    private static final class Config {
        private final String accessKey;
        private final String secretKey;
        private final String bucket;
        private final String domain;
        private final String region;
        private final String uploadEndpoint;
        private final String rsEndpoint;
        private final String apiEndpoint;
        private final boolean privateBucket;
        private final boolean https;
        private final long urlExpireSeconds;
        private final long tokenExpireSeconds;

        private Config(String accessKey, String secretKey, String bucket, String domain, String region,
                       String uploadEndpoint, String rsEndpoint, String apiEndpoint, boolean privateBucket,
                       boolean https, long urlExpireSeconds, long tokenExpireSeconds) {
            this.accessKey = accessKey;
            this.secretKey = secretKey;
            this.bucket = bucket;
            this.domain = domain;
            this.region = region;
            this.uploadEndpoint = uploadEndpoint;
            this.rsEndpoint = rsEndpoint;
            this.apiEndpoint = apiEndpoint;
            this.privateBucket = privateBucket;
            this.https = https;
            this.urlExpireSeconds = urlExpireSeconds;
            this.tokenExpireSeconds = tokenExpireSeconds;
        }

        private static Config fromEnvironment() {
            return new Config(required("QINIU_ACCESS_KEY"), required("QINIU_SECRET_KEY"),
                    required("QINIU_BUCKET"), required("QINIU_DOMAIN"),
                    System.getenv().getOrDefault("QINIU_REGION", "z0"),
                    System.getenv().getOrDefault("QINIU_UPLOAD_ENDPOINT", "https://up-z0.demo.kodo.local"),
                    System.getenv().getOrDefault("QINIU_RS_ENDPOINT", "https://rs.demo.kodo.local"),
                    System.getenv().getOrDefault("QINIU_API_ENDPOINT", "https://api.demo.kodo.local"),
                    Boolean.parseBoolean(System.getenv().getOrDefault("QINIU_PRIVATE", "false")),
                    !"http".equalsIgnoreCase(System.getenv().getOrDefault("QINIU_SCHEME", "https")),
                    longValue("QINIU_URL_EXPIRE_SECONDS", 3600), longValue("QINIU_TOKEN_EXPIRE_SECONDS", 3600));
        }

        private static long longValue(String name, long defaultValue) {
            String value = System.getenv(name);
            return value == null || value.isEmpty() ? defaultValue : Long.parseLong(value);
        }

        private static String required(String name) {
            String value = System.getenv(name);
            if (value == null || value.isEmpty()) {
                throw new IllegalArgumentException("请设置环境变量 " + name);
            }
            return value;
        }
    }
}
