# 七牛 Python 上传、下载与 RS 接口测试脚本

所有脚本均使用 Python 标准库，无需安装第三方依赖。以下新增下载和 RS 使用说明，原上传说明保留在后面。

## 下载脚本 qiniu_download.py

在脚本顶部配置 `AK`、`SK`、`DOWNLOAD_HOST`。下载域名必须绑定目标 bucket，不是 UP_HOST；无需单独填写 bucket。公开下载不需要 AK/SK。

| 功能 | 命令 |
| --- | --- |
| 私有下载 | `python3 qiniu_download.py '完整业务key' ./file.bin` |
| 公开下载 | `python3 qiniu_download.py '完整业务key' ./file.bin --public` |
| 签名有效期 7200 秒 | `python3 qiniu_download.py '完整业务key' ./file.bin --expires 7200` |
| 帮助 | `python3 qiniu_download.py --help` |

使用完整对象 key，而不是下载 URL。默认私有下载签名有效期 3600 秒。流式写入文件，不覆盖已有文件；父目录必须存在。失败时清理本次未完成文件。不自动跟随重定向，不自动重试，不支持断点续传。

## RS 脚本 qiniu_rs.py

在脚本顶部配置 `AK`、`SK`、`BUCKET_NAME`、`RS_HOST`。RS_HOST 是元数据管理服务地址，不是上传或下载域名。默认 `AUTH_SCHEME = "Qiniu"`；旧环境可改为 `"QBox"`，以服务端支持情况为准。

| 功能 | 命令 |
| --- | --- |
| stat | `python3 qiniu_rs.py stat '完整业务key'` |
| 修改 MIME | `python3 qiniu_rs.py chgm '完整业务key' --mime image/jpeg` |
| 修改自定义元数据 | `python3 qiniu_rs.py chgm '完整业务key' --meta source=test` |
| 设置 30 天后删除 | `python3 qiniu_rs.py deleteAfterDays '完整业务key' 30` |
| 取消过期删除 | `python3 qiniu_rs.py deleteAfterDays '完整业务key' 0` |
| 删除对象 | `python3 qiniu_rs.py delete '完整业务key' --yes` |
| 批量操作 | `python3 qiniu_rs.py batch ./operations.json --yes` |
| 帮助 | `python3 qiniu_rs.py --help` |

删除不可逆；单对象 delete 要求 --yes。deleteAfterDays 会直接修改生命周期，执行前请确认 key 和天数，0 表示取消过期删除而非立即删除。

### batch 文件格式

自行创建 UTF-8 编码的 `operations.json`，示例：

```json
[
  {"op": "stat", "key": "UDMP-demo-app001-20261120-0001/1"},
  {"op": "chgm", "key": "example.txt", "mime": "text/plain", "metadata": {"source": "test"}},
  {"op": "deleteAfterDays", "key": "example.txt", "days": 30}
]
```

每次 1 到 1000 项，所有操作使用配置中的 BUCKET_NAME。支持 stat、chgm、deleteAfterDays、delete。delete 示例为 `{"op":"delete","key":"example.txt"}`。包含修改或删除的 batch 必须添加 --yes；纯 stat 批量查询无需 --yes。

脚本输出 HTTP 状态及 JSON 响应，空响应不强行解析；非成功状态或 batch 子操作失败返回非零退出码。不自动重试或跳转。

## 下载与 RS 共同说明

- Python 3.7 语法及离线基础检查已通过；未在真实 Python 3.7.9 或存储服务联调。
- HTTPS 默认验证证书，可用 `SSL_CERT_FILE` 配置信任的私有 CA。机器仍需能访问目标服务。
- 使用 HTTPS，真实 AK/SK 不要提交到版本库或分享给他人。
- 这些是 API 请求测试脚本，不是 appid 路由网关。测试网关时将服务域名设为对应网关入口，并使用完整业务 key。

---

# 上传脚本说明

`qiniu_upload.py` 直接调用七牛上传 HTTP API，支持直传、V1 分片和 V2 分片。在脚本中配置 AK、SK、空间名和上传域名后，运行时只需指定上传方式和本地文件。

## 1. 离线运行准备

脚本仅使用 Python 标准库，兼容 Python 3.7.9 及更高版本，无需 pip、requests、SDK 或联网安装依赖。将目录复制到目标机器后直接运行。

```bash
cd qiniu_api_test_script
python3 --version
python3 qiniu_upload.py --help
```

不需要执行 `pip install -r requirements.txt`。旧版依赖中的 requests 2.32.4 不支持 Python 3.7，新版已移除该依赖。

“离线”指无需访问互联网下载依赖；机器仍必须能访问 `UP_HOST` 对应的内网上传服务，且 DNS、端口可用。Python 安装需包含标准库 `ssl` 及其 OpenSSL 支持。Python 3.7 已停止安全维护，条件允许时建议升级，但本脚本不要求先升级。

HTTPS 默认验证服务器证书。私有 CA 可设置 `SSL_CERT_FILE` 指向可信 PEM CA 文件，例如 Linux/macOS 下使用 `export SSL_CERT_FILE=/path/to/ca.pem`；不要关闭证书验证。脚本直接连接上传服务，不读取 HTTP_PROXY/HTTPS_PROXY 环境变量。

Windows 如果使用 `python` 命令，请将文档中的 `python3` 替换为 `python`。

相关文件：

| 文件 | 用途 |
| --- | --- |
| `qiniu_upload.py` | 上传脚本 |
| `requirements.txt` | 无第三方依赖的说明文件，无需安装 |
| `test_qiniu_upload.py` | 离线测试，不向真实空间上传 |

## 2. 配置

打开 `qiniu_upload.py`，在顶部找到以下四项，将空字符串替换为实际值：

| 配置项 | 填写内容 | 注意事项 |
| --- | --- | --- |
| `AK` | 七牛账号的 AccessKey | 与 SK 配对，需有目标空间上传权限 |
| `SK` | 对应的 SecretKey | 属于敏感密钥，不要泄露 |
| `BUCKET_NAME` | 目标空间名，例如 `my-bucket` | 只填写空间名，不加 URL、目录或文件名 |
| `UP_HOST` | 该空间所在区域的上传服务地址 | 推荐完整 HTTPS URL；不是 CDN 下载域名，也不是 S3 endpoint |

填写时保留字符串两侧的引号，不要在值中加入多余空格。例如空间名配置可写为 `BUCKET_NAME = "my-bucket"`。

### 上传域名填写规则

- 必须填写实际可用、可信且与空间区域匹配的上传域名。
- 推荐格式为 `https://你的上传域名`，不要包含 API 路径、查询参数或账号密码。
- 只填写域名而不写协议时，脚本会自动补充 `https://`。
- 私有环境如必须使用 HTTP，可显式填写 `http://你的上传域名`；脚本会输出警告，因为上传凭证和文件将明文传输。
- 不确定域名时，请先确认空间所属区域及对应上传入口，不要直接填下载加速域名。

### 凭证处理

脚本在本地通过 AK/SK 自动生成上传 token，无需手动配置 token，也无需设置 `QINIU_UPTOKEN` 环境变量。

- token 有效期为 24 小时，从脚本运行时开始计算。
- token 的上传范围限制为当前空间和目标文件名。
- 默认设置 `insertOnly = 1`，禁止覆盖已有同名对象。
- SK 只参与本地签名，不作为上传请求参数发送。

**填入真实 AK/SK 后，不要将脚本提交到 Git、上传到公开平台或发送给他人。分享前务必清空密钥配置。**

## 3. 使用

命令格式：

```bash
python3 qiniu_upload.py <上传方式> <本地文件路径>
```

### 直传

```bash
python3 qiniu_upload.py 直传 ./photo.jpg
```

英文参数等价写法：

```bash
python3 qiniu_upload.py direct ./photo.jpg
```

使用流式表单上传，不会一次性把整个文件读入内存。

### 分片上传（默认 V2）

```bash
python3 qiniu_upload.py 分片 ./video.mp4
```

以下两种写法与之等价：

```bash
python3 qiniu_upload.py multipart ./video.mp4
python3 qiniu_upload.py v2 ./video.mp4
```

V2 流程：初始化上传 → 按顺序上传分片并校验 MD5 → 合并文件。

### V1 分片上传

```bash
python3 qiniu_upload.py v1 ./archive.zip
```

V1 流程：按顺序调用 `mkblk` 上传完整块并校验 CRC32 → 调用 `mkfile` 合并文件。每个块一次上传完成，无需额外调用 `bput`。

### 路径包含空格

使用引号包裹路径：

```bash
python3 qiniu_upload.py 分片 "/Users/yourname/Downloads/my video.mp4"
```

可使用绝对路径或相对路径；相对路径以当前终端所在目录为基准。一次运行仅上传一个普通文件，不支持直接上传目录。

### 查看帮助

```bash
python3 qiniu_upload.py --help
```

## 4. 文件名和上传结果

目标对象 key 使用本地文件的文件名，不包含本地目录。例如：

| 本地文件 | 目标 key |
| --- | --- |
| `/data/video.mp4` | `video.mp4` |
| `./images/photo.jpg` | `photo.jpg` |

因此，不同目录下的同名文件会使用同一个目标 key。脚本默认禁止覆盖；需要使用不同 key 时，先重命名本地文件再上传。当前命令行不提供自定义 key 或覆盖开关。

上传成功后，终端输出服务端返回的 JSON，通常包含 `key` 和 `hash`。分片进度输出到标准错误，最终 JSON 输出到标准输出；成功退出码为 `0`，上传错误退出码为 `1`。

可将结果保存到文件：

```bash
python3 qiniu_upload.py v2 ./video.mp4 > upload-result.json
```

请同时确认进程退出码；仅创建了结果文件不代表上传成功。

## 5. 当前限制

- V1 和 V2 默认使用 4 MiB 块/片，最后一块/片可小于该大小。
- V2 最多 10000 个分片；当前固定分片大小下最大约 39.06 GiB，仍需满足服务端及空间限制。
- V2 模式拒绝空文件；空文件请使用直传。
- 顺序上传，不支持并发、自动重试或跨进程断点续传。
- 上传过程中不要修改源文件。
- 网络连接超时为 10 秒，读取超时为 120 秒；不是整个任务的总时限。
- V2 在分片阶段失败或中断时，会尝试删除本次未完成的分片。清理失败时由服务端按过期机制处理。
- 最终合并请求如果失败或超时，服务端可能已经完成上传。脚本不会自动重试或删除，请先检查对象及服务日志。

## 6. 常见问题

| 现象 | 处理方法 |
| --- | --- |
| 提示填写配置 | 检查脚本顶部四项配置是否都已填写 |
| 仍提示安装 requests 或 requests_toolbelt | 正在运行旧脚本，请替换为新版零依赖脚本 |
| 缺少 ssl / _ssl 模块 | Python 标准库安装不完整，请由环境管理员修复 Python/OpenSSL；不是 pip 依赖问题 |
| TLS 校验或握手失败 | 检查证书域名、系统时间、系统 CA 和 OpenSSL 版本；私有 CA 用 SSL_CERT_FILE 指定 |
| 文件不存在或不可读 | 检查路径、当前目录和读取权限；路径有空格时加引号 |
| 鉴权或权限错误 | 检查 AK/SK 是否配对、空间权限、区域上传域名和本机时间 |
| 同名文件已存在 | 默认禁止覆盖；改用不同本地文件名，或先核实已有对象 |
| HTTP 错误但没有响应正文 | 脚本为避免泄露凭证，不输出错误响应正文；使用输出的 HTTP 状态码和 `X-Reqid` 排查日志 |
| 网络超时或合并失败 | 先确认服务端是否已经保存对象，不要直接重复上传 |
| V2 超过 10000 片 | 当前固定 4 MiB 分片配置不支持该文件大小，需要修改实现后再使用 |

## 7. 离线测试

```bash
python3 -B -m unittest -v test_qiniu_upload
```

测试覆盖 token 策略解析、域名校验、编码、V1/V2 分片流程和 V2 失败清理，以及本机 HTTP 服务上的流式直传（含空文件和中文文件名）、分片请求、错误响应和禁止重定向。测试仅监听 127.0.0.1 的临时端口，不访问真实空间。

本次在 Python 3.9.6 下禁用第三方 site-packages 后，8 项测试全部通过，并通过 Python 3.7 语法检查；尚未在实际 Python 3.7.9 解释器及目标存储环境联调。请在目标机器执行上述测试，并先使用小文件验证真实环境。

## 8. Kodo 存储用户 AK/SK 批量脚本

`qiniu_kodo_aksk_batch.py` 用 Python 标准库批量创建或禁用多个存储用户的 AK/SK。脚本默认只预览，不发送请求；创建和禁用都必须显式提供 `--yes`，真正执行还需 `--execute`。不会打印 Secret Key。

CF 文档核实到两套入口，不能混用：

- 旧版 access：创建 `GET /newAccess?app=<AppName>`；禁用/启用 `GET /setKeyState?app=<AppName>&key=<AccessKey>&state=<State>`。
- admin 映射：创建 `POST /admin/accessKeys/`；禁用/启用 `PUT /admin/accessKeys/<accessKey>`，请求体包含 `state`、`uid`。

具体基础 URL、鉴权头和状态值需以部署版本接口文档为准；脚本默认使用旧版 access，禁用状态默认写为 `disabled`，若服务端要求 `0` 或其他值请用 `--state` 调整。

### CSV 文件

创建 `users.csv`：

```csv
app,key,uid
storage-user-a,
storage-user-b,
```

创建时 `app` 必填；禁用时 `key` 必填。`uid` 仅 admin 接口使用。不要把 SK、密码或 Token 写入 CSV。

### 预览和执行

```bash
python3 qiniu_kodo_aksk_batch.py create users.csv
python3 qiniu_kodo_aksk_batch.py create users.csv --base-url https://kodo-admin.example.com --token 'Bearer TOKEN' --execute --yes
python3 qiniu_kodo_aksk_batch.py disable users.csv --state disabled --base-url https://kodo-admin.example.com --token 'Bearer TOKEN' --execute --yes
```

建议先预览，再只在确认接口路径、鉴权、状态值和用户清单后执行。脚本逐用户输出 HTTP 状态，失败项返回非零退出码；不会自动重试，避免重复创建密钥。`--insecure` 仅限测试，生产环境不要关闭 TLS 校验。

## 9. Kodo 文件事件通知回调 URL 批量修改

`qiniu_kodo_callback_batch.py` 使用 Python 标准库批量修改 Kodo 空间的文件事件通知回调 URL。本 README 以下内容按**旧版接口**说明，执行时使用 `--api old`。脚本默认只预览，不发送请求；实际修改必须同时指定 `--execute --yes`。

### 旧版接口

旧版事件通知规则接口均使用普通用户权限和 `application/x-www-form-urlencoded` 请求体：

| 目的 | 方法与路径 | 关键参数 |
| --- | --- | --- |
| 新建规则 | `POST /events/add` | `bucket`、`name`、`prefix`、`suffix`、一个或多个 `event`、一个或多个 `callbackURL` |
| 修改规则 | `POST /events/update` | 同新建规则；本脚本调用该接口 |
| 查询规则 | `POST /events/get` | `bucket`、`name` |
| 删除规则 | `POST /events/delete` | `bucket`、`name` |

`name` 在 bucket 内唯一，长度小于 50，且只能包含字母、数字、下划线。`prefix`、`suffix` 可选；未设置时匹配所有对象。当前脚本只变更回调地址及事件列表，不会自动读取并回填旧规则的前缀、后缀或其他配置，因此执行前必须确认同名规则的完整配置。

可用事件包括：`put`、`mkfile`、`delete`、`copy`、`move`、`append`、`disable`、`enable`、`restoreArchive`、`freezeArchive`、`deleteMarkerCreate`、`predelete`。一个规则可以设置多个 `event` 和多个 `callbackURL`；回调地址按顺序重试。

原文：

- [生命周期、事件通知对外提供管理接口](https://cf.qiniu.io/pages/viewpage.action?pageId=80456755)
- [bucket 事件通知规则](https://cf.qiniu.io/pages/viewpage.action?pageId=37005605)
- [存储空间域名](https://cf.qiniu.io/pages/viewpage.action?pageId=39826684)

### CSV 文件

由于 CSV 中逗号会分隔字段，多个事件应写在双引号中：

```csv
bucket,name,callback_url,events
bucket-a,rule_1,https://callback.example.com/kodo,"put,delete"
bucket-b,rule_2,https://callback.example.com/kodo,delete
```

`bucket`、`name`、`callback_url` 必填；`events` 可选，默认 `put`。规则名称必须少于 50 个字符，且只能含字母、数字和下划线。脚本只接受完整的 HTTP/HTTPS 回调地址。

### 预览和执行

先用 dry-run 核对每条规则的 bucket、名称、回调地址与事件列表；此操作不会发起 HTTP 请求：

```bash
cd /Users/zhangxunling/CodeBuddy/20261112161734/qiniu_api_test_script
python3 qiniu_kodo_callback_batch.py callbacks.csv --api old
```

确认无误后，再显式执行旧版更新接口：

```bash
python3 qiniu_kodo_callback_batch.py callbacks.csv \
  --api old \
  --base-url https://kodoapi.example.com \
  --token 'Authorization-Value' \
  --execute --yes
```

也可通过环境变量传入服务地址和鉴权头，避免写入 Shell 历史：

```bash
export KODO_API_URL='https://kodoapi.example.com'
export KODO_API_TOKEN='Authorization-Value'
python3 qiniu_kodo_callback_batch.py callbacks.csv --api old --execute --yes
```

脚本将表单字段编码为 `application/x-www-form-urlencoded`；`events` 会映射为重复的 `event` 参数。脚本逐条输出 HTTP 状态；任何失败项都会返回非零退出码，不自动重试。`--insecure` 仅限测试环境。请先以单条规则联调，确认部署环境的 API 基础地址和认证头格式。

## 10. Java SDK Demo

Java SDK 示例已拆分到独立目录，包含单独的 Maven 配置、源代码和 README：

```text
java_sdk_demo/
├── pom.xml
├── README.md
└── src/main/java/example/QiniuKodoCli.java
```

详细说明请阅读 [`java_sdk_demo/README.md`](java_sdk_demo/README.md)。

## 11. S3 脚本 qiniu_s3.py

`qiniu_s3.py` 使用 Python 标准库实现 S3 REST API 和 AWS Signature Version 4（SigV4）签名，无需安装第三方依赖。支持普通上传、S3 分片上传、下载、元数据查询、对象列表和删除。

### S3 配置

打开 `qiniu_s3.py`，配置以下项目：

| 配置项 | 说明 |
| --- | --- |
| `AK` | S3 Access Key ID |
| `SK` | S3 Secret Access Key |
| `BUCKET_NAME` | S3 存储桶名称 |
| `ENDPOINT` | S3 服务地址，不包含 bucket、路径和查询参数，例如 `https://s3.example.com` |
| `REGION` | 服务端要求的签名区域，例如 `us-east-1` |
| `ADDRESSING_STYLE` | `path` 使用 `/bucket/key`；`virtual` 使用 `/key` 且 bucket 放在域名前 |
| `SESSION_TOKEN` | 临时凭证使用；长期 AK/SK 留空 |

HTTPS 默认验证证书。私有 CA 可设置 `SSL_CERT_FILE` 指向 PEM 格式 CA 文件。不要把真实 AK/SK 提交到 Git 或发送给他人。

### S3 普通上传

```bash
python3 qiniu_s3.py put ./file.bin --key 'business/file.bin'
```

默认使用 `If-None-Match: *` 防止覆盖；明确允许覆盖时：

```bash
python3 qiniu_s3.py put ./file.bin --key 'business/file.bin' --overwrite
```

### S3 分片上传

分片上传不是默认自动切换，需要显式使用 `multipart`：

```bash
python3 qiniu_s3.py multipart ./large.bin --key 'business/large.bin' --part-size 64
```

执行流程为：

```text
CreateMultipartUpload → UploadPart × N → CompleteMultipartUpload
```

其中 `--part-size` 单位为 MiB，默认 64 MiB，最小 5 MiB；最后一片可以小于 5 MiB，最多 10000 片。上传异常或按 `Ctrl+C` 中断时，脚本会尝试调用 `AbortMultipartUpload` 清理未完成上传。

当前分片上传为顺序执行，不支持断点续传、并发上传和自动重试。完成请求即使返回 HTTP 200，也会继续解析 XML，避免遗漏服务端返回的错误信息。

### S3 下载、元数据和对象管理

| 功能 | 命令 | S3 接口 |
| --- | --- | --- |
| 下载 | `python3 qiniu_s3.py get 'business/file.bin' /tmp` | `GetObject` |
| 查询元数据 | `python3 qiniu_s3.py head 'business/file.bin'` | `HeadObject` |
| 列举对象 | `python3 qiniu_s3.py list --prefix 'business/'` | `ListObjectsV2` |
| 删除对象 | `python3 qiniu_s3.py delete 'business/file.bin' --yes` | `DeleteObject` |

`get` 的目标可以是已有目录或完整文件路径，不覆盖本地已有文件。`list` 单次最多返回 1000 个对象，下一页使用输出的 `nextContinuationToken`：

```bash
python3 qiniu_s3.py list --prefix 'business/' --token '下一页令牌'
```

删除前必须显式指定 `--yes`。版本化桶中，不带 `versionId` 的删除可能创建删除标记。

### S3 生命周期配置

查询桶的完整生命周期配置：

```bash
python3 qiniu_s3.py lifecycle
```

将完整配置保存为 UTF-8 的 `lifecycle.xml`，例如仅对 `logs/` 前缀设置创建 30 天后过期：

```xml
<LifecycleConfiguration xmlns="http://s3.amazonaws.com/doc/2006-03-01/">
  <Rule>
    <ID>expire-logs</ID>
    <Filter><Prefix>logs/</Prefix></Filter>
    <Status>Enabled</Status>
    <Expiration><Days>30</Days></Expiration>
  </Rule>
</LifecycleConfiguration>
```

```bash
python3 qiniu_s3.py lifecycle --file lifecycle.xml --yes
```

**该操作替换桶的全部生命周期规则，不是追加，也不是对单个 key 设置倒计时。** 先查询并备份原有规则，再提交包含所有需要保留规则的完整 XML。查询输出包含 HTTP 状态行，保存为 XML 时只保留 XML 内容。生命周期异步执行；版本化桶的当前版本过期与非当前版本清理是不同规则。当前脚本不提供删除整个生命周期配置的命令。

### S3 修改 MIME

```bash
python3 qiniu_s3.py mime 'business/file.txt' 'text/plain' --yes
```

先通过 `HeadObject` 读取属性，再用 `CopyObject` 同桶同 key 复制并替换 `Content-Type`，保留自定义元数据及支持的缓存、编码等属性，复制标签，并使用源对象 ETag 做条件校验。

- 复制会重置 ACL，不保留原对象 ACL；启用版本控制时会生成新版本。
- 当前不支持超过 5 GiB 对象的 MIME 修改，也不支持 SSE-C 对象。
- 不要在操作期间并发修改目标对象；复制不是原子元数据更新。
- 请先在测试对象验证兼容服务行为及权限。

### S3 批量删除

创建 UTF-8 的 `keys.json`：

```json
[
  "business/a.txt",
  "business/b.txt",
  {"key": "business/c.txt", "versionId": "需要删除的实际版本ID"}
]
```

不需要指定版本时删除示例中的第三项，或换成普通 key 字符串。

```bash
python3 qiniu_s3.py delete-batch keys.json --yes
```

每次 1～1000 项，仅支持 `key` 和可选的 `versionId`。调用 `POST /?delete`，发送 XML 和 Content-MD5 校验值。输出 `deleted` 和 `errors`，即使 HTTP 200，只要存在逐项错误也返回非零退出码。

**删除可能不可恢复。** 版本化桶不指定版本可能产生删除标记，指定版本则删除对应版本。该命令不是可混合查询、修改和删除的通用 batch 接口。

### S3 输出与 HTTP

上传、下载、查询和删除的响应头输出已过滤，仅保留文件属性、自定义元数据及校验信息，不显示 Server、连接、请求 ID 或内部调试头。仍保留 HTTP 状态、上传进度、安全警告和错误信息；列表、生命周期、批量删除输出各自的业务结果。

支持 `ENDPOINT = 'http://服务地址:端口'`，服务端必须支持 HTTP；不写协议时默认 HTTPS。HTTP 不加密，仅建议可信内网测试使用。SigV4 签名不替代传输加密。

### S3 官方接口参考

- [GetBucketLifecycleConfiguration](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetBucketLifecycleConfiguration.html)
- [PutBucketLifecycleConfiguration](https://docs.aws.amazon.com/AmazonS3/latest/API/API_PutBucketLifecycleConfiguration.html)
- [CopyObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_CopyObject.html)
- [DeleteObjects](https://docs.aws.amazon.com/AmazonS3/latest/API/API_DeleteObjects.html)

- [PutObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_PutObject.html)
- [CreateMultipartUpload](https://docs.aws.amazon.com/AmazonS3/latest/API/API_CreateMultipartUpload.html)
- [UploadPart](https://docs.aws.amazon.com/AmazonS3/latest/API/API_UploadPart.html)
- [CompleteMultipartUpload](https://docs.aws.amazon.com/AmazonS3/latest/API/API_CompleteMultipartUpload.html)
- [AbortMultipartUpload](https://docs.aws.amazon.com/AmazonS3/latest/API/API_AbortMultipartUpload.html)
- [GetObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html)
- [HeadObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_HeadObject.html)
- [ListObjectsV2](https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectsV2.html)
- [DeleteObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_DeleteObject.html)
- [AWS SigV4 签名规范](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_sigv-create-signed-request.html)

S3 离线测试：

```bash
python3 -B -m unittest discover -s . -p 'test_qiniu_s3.py' -v
```

当前 8 项 S3 离线测试覆盖 SigV4 签名向量、URL 编码、本机 HTTP 请求、普通上传下载、分片上传、生命周期 XML 与 MD5、修改 MIME 保留元数据、复制响应内嵌错误、批量删除逐项错误以及修改操作确认保护。未在真实 S3 服务或 Python 3.7.9 解释器上联调，已通过 Python 3.7 语法检查。

## 9. 参考 CF 文档

以下链接需要有 CF 访问权限：

- [表单上传示例](https://cf.qiniu.io/pages/viewpage.action?pageId=12489046)
- [分片上传 V1](https://cf.qiniu.io/pages/viewpage.action?pageId=37005617)
- [V2 上传接口实现](https://cf.qiniu.io/pages/viewpage.action?pageId=21007954)
