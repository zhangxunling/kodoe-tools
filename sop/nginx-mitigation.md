# OpenResty / Nginx 五项安全漏洞临时缓解与回退 SOP

[返回工具索引](../README.md)

**适用范围**：暂时不能升级的自管 Linux OpenResty 节点。以下操作使用同一个有权限的 Bash 会话，按单节点灰度编写。示例路径、服务名、域名和 IP 必须按现场替换。容器、Ingress 或配置中心托管的实例应修改配置源，使用原发布和回退流程。

**优先升级**：[Nginx 官方安全公告](https://nginx.org/en/security_advisories.html)列出的这五项上游修复起点为稳定分支 1.30.7、主线分支 1.31.9。**不要直接用这些版本号判断 OpenResty 是否已修复**，应按实际软件包、供应商补丁记录和构建说明确认。临时关闭功能不等于修复二进制。

## 1. 确认变更范围

| 公告 | 变更项 | 执行前提 |
| --- | --- | --- |
| CVE-2026-123007、CVE-2026-123633 | 停用客户端 HTTP/2，保留 HTTPS | 确认原生 gRPC 等依赖已迁移 |
| CVE-2026-123634 | 固定代理主机名或停用相关 SSI、Mirror 子请求 | 确认动态路由、DNS 切换、页面拼装及流量镜像需求 |
| CVE-2026-121810 | 停用 HTTP/3、QUIC 及相关通告 | 确认客户端可回退到 TCP HTTPS |
| CVE-2026-113425 | 停用邮件代理 | SMTP、IMAP、POP3 已切流或获准停机 |

记录变更单号、节点、业务域名、端口、负责人、回退人、维护窗口、观察时长及错误率和 P95 告警阈值。只实施已批准的变更项；依赖无法迁移时，改走补丁升级方案。**任一步检查失败，先停止，不要继续加载配置。**

## 2. 核对运行实例和配置路径

### 2.1 确认服务、二进制和启动参数

```bash
hostname -f
date -Is
command -v openresty
readlink -f "$(command -v openresty)"
openresty -v 2>&1
openresty -V 2>&1
ps -eo pid,ppid,args | grep '[m]aster process'
systemctl list-units --type=service --all | grep -Ei 'openresty|nginx'
```

以实际服务单元为准。以下假设为 `openresty.service`；手动启动的实例跳过 systemd 命令，从进程参数确认主进程 PID。

```bash
unit=openresty.service
systemctl show "$unit" -p MainPID -p ExecStart -p ExecReload -p WorkingDirectory
systemctl status "$unit" --no-pager
master=$(systemctl show "$unit" -p MainPID --value)
readlink -f "/proc/$master/exe"
ps -p "$master" -o pid,args
```

确认 `MainPID` 非零且正在运行，`/proc` 指向的二进制与 `openresty` 对应同一实例。若有多个实例、路径不一致或二进制已被替换，先核对发布记录，不能直接操作默认实例。

### 2.2 统一后续命令参数

从 `ExecStart` 和 `openresty -V` 的 `--prefix`、`--conf-path` 确认配置位置。下面是常见路径示例，不要假定一定使用 `/etc/nginx`。

```bash
conf=/usr/local/openresty/nginx/conf/nginx.conf
opts=()
# 若启动时显式指定了前缀和配置文件，按实际值启用下一行：
# opts=(-p /usr/local/openresty/nginx/ -c "$conf")
test -f "$conf" && openresty -t "${opts[@]}"
```

如启动参数包含影响配置或 PID 路径的 `-g` 指令，检查时也要保持一致。确认输出的主配置路径与 `conf` 相符，且返回 `syntax is ok` 和 `test is successful`，否则停止。`opts` 为空时，后文的 `openresty -T "${opts[@]}"` 即 `openresty -T`。

## 3. 备份并定位配置

### 3.1 保存变更前快照

```bash
umask 077
backup=$(mktemp -d /root/openresty-change.XXXXXXXX) &&
  mkdir "$backup/files" &&
  openresty -T "${opts[@]}" > "$backup/before.txt" 2> "$backup/before.log" &&
  printf '备份目录：%s\n' "$backup"
cat "$backup/before.log"
grep '^# configuration file ' "$backup/before.txt"
less "$backup/before.txt"
```

必须确认备份目录创建成功、命令退出码为 0 且配置快照非空。`openresty -T` 解析磁盘配置及 include，不代表正在运行的 worker 已加载这些内容。**快照只用于比较，不得直接覆盖主配置**。配置可能含凭据，备份不得上传 Git 或公开粘贴。

### 3.2 按配置文件定位相关指令

以下命令只查看本机配置快照。输出中的数字是快照行号，编辑时请在实际源文件内定位。多行指令、继承、Lua 生成的路由和上游返回的响应头仍需人工核对。

```bash
show_config() {
  awk -v pattern="$2" '
    /^# configuration file / {file=$0; next}
    /^[[:space:]]*#/ {next}
    tolower($0) ~ pattern {print file, NR, $0}
  ' "$1"
}
pattern='^[[:space:]]*(listen|http2|http3|http3_hq|quic_[a-z_]+|resolver|proxy_pass|grpc_pass|ssi|mirror|mail|auth_http|protocol|error_log|include)[[:space:]{]|alt-svc'
show_config "$backup/before.txt" "$pattern" > "$backup/directives.before"
less "$backup/directives.before"
```

### 3.3 逐个备份要修改的真实文件

将下列 `files` 改成变更清单中的**全部现有文件绝对路径**，包括外部 include。使用 `readlink -e` 解析软链接，后续编辑和恢复都针对真实文件。示例使用 GNU `cp --parents`；不要将 `.bak` 放进可能被通配符加载的目录。

```bash
files=("$conf")
# 比如还需修改站点配置时，按实际绝对路径加到列表中：
# files+=(/usr/local/openresty/nginx/conf/conf.d/example.conf)
backup_configs() {
  local file real
  for file in "${files[@]}"; do
    real=$(readlink -e -- "$file") || return 1
    [[ -f "$real" ]] || return 1
    cp -a --parents -- "$real" "${backup:?}/files/" || return 1
    cmp -s -- "$real" "$backup/files$real" || return 1
    printf '%s\n' "$real" >> "$backup/manifest" || return 1
  done
}
backup_configs && cat "$backup/manifest"
```

核对清单与实际变更范围一致。**不要在编辑后重复备份覆盖原件**。如需新增文件，单独记录其绝对路径供回退使用。

## 4. 记录基线并摘流

在获准的业务入口执行下面的只读检查。将域名、灰度节点 IPv4、端口及健康检查路径换成实际值。`--resolve` 保留业务 Host 和 SNI；使用内部 CA 时给 curl 指定 `--cacert`，不要跳过证书验证。

```bash
host=service.example.com
node=192.0.2.10
port=443
health=/health
check_https() {
  curl --noproxy '*' --resolve "$host:$port:$node" \
    --connect-timeout 5 --max-time 15 -sS -D - -o /dev/null \
    -w 'status=%{http_code} protocol=%{http_version} total=%{time_total}s\n' \
    "https://$host:$port$health"
}
check_https > "$backup/https.before" && cat "$backup/https.before"
ss -lunp > "$backup/udp.before"
ss -lntp > "$backup/tcp.before"
ps --ppid "$master" -o pid,etime,args
```

确认返回码、延迟及业务监控正常。确认剩余容量后，在实际负载均衡控制台将**一台**节点设为排空，等待活跃连接降至批准范围。单节点须进入已批准的维护窗口。不要同时修改所有节点。

## 5. 分项修改

使用 `cat "$backup/manifest"` 核对路径，再用 `vi` 打开对应文件。以下片段只描述要改的指令，不能整体覆盖现有 `server` 或 `location`。每完成一项都执行 `openresty -t "${opts[@]}"`；全部完成前不要 reload。

### 5.1 HTTP/2：两项公告合并处理

```bash
grep -En 'http2|grpc_pass' "$backup/directives.before"
vi "$conf"
```

如果指令在 include 文件中，改用清单中的实际文件。旧版监听语法只删除 `http2` 参数，其他监听选项、证书与 TLS 配置保持不变。

```nginx
# 修改前
# listen 443 ssl http2;
# listen [::]:443 ssl http2;
# 修改后
listen 443 ssl;
listen [::]:443 ssl;
```

对于支持独立指令、原来配置 `http2 on;` 的实例，在对应作用域改为：

```nginx
http2 off;
```

检查 `http`、各 `server` 及共享端口的 IPv4/IPv6 虚拟主机。不要在不支持该指令的旧版本中新增它。`proxy_http_version` 控制的是上游协议，不能代替关闭客户端 HTTP/2。

### 5.2 Resolver：动态代理、SSI 和 Mirror

```bash
grep -En 'resolver|proxy_pass|ssi[[:space:]]|mirror[[:space:]]' "$backup/directives.before"
grep -En 'proxy_pass[^;]*\$' "$backup/directives.before"
```

按 [F5 公告](https://my.f5.com/manage/s/article/K000163925)核对代理主机名是否含变量，以及 SSI、Mirror 子请求是否解析相同后端名。`proxy_pass http://backend$request_uri;` 的变量只位于 URI，不能仅凭这一行判断需要改路由。根据业务选择以下方案。

**方案 A：后端固定。** 仅当 `$backend` 始终指向同一后端且允许调整 DNS 刷新方式时使用。原配置示例：

```nginx
location /api/ {
    set $backend backend.example.com:8080;
    proxy_pass http://$backend;
}
```

在 `http` 中、原 `server` 外定义组：

```nginx
upstream backend_api {
    server backend.example.com:8080;
}
```

在原 `location` 内将代理行改为下列内容；若原有 Host 已显式配置则保留其业务语义。不要删除仍被其他指令引用的变量。

```nginx
proxy_pass http://backend_api;
```

核对实际 Host（默认值可能变为组名）、路径、尾斜杠、查询参数、签名、HTTPS 上游 SNI 和 DNS 切换策略。不可将多租户路由合并成一个固定后端。

**方案 B：保留动态代理。** 确认允许停止相关子请求后，将 `ssi on;` 改为 `ssi off;`；将同一作用域内全部相关 `mirror /路径;` 替换为一条 `mirror off;`。仅修改已启用的功能，检查子级覆盖。

```nginx
# 仅在原来启用相应功能的作用域使用
ssi off;
mirror off;
```

不要全局删除 `resolver`。如果动态路由和子请求均需保留，停止该项配置变更并安排升级。

### 5.3 HTTP/3 与 QUIC

```bash
grep -inE 'http3|quic|alt-svc' "$backup/directives.before"
ss -lunp | grep -F ":$port "
```

1. 移除整条 QUIC 监听，不能只删除 `quic` 关键词。保留所有原有 TCP HTTPS 监听，不新增重复监听。
2. 若原来已启用 `http3 on;`，改为 `http3 off;`。未编译该模块时不要添加该指令。
3. 删除 `Alt-Svc` 中的 `h3` 通告，保留其他条目。若由 CDN、负载均衡或上游发布，还需在对应配置源处理。

```nginx
# 停用以下原有指令的示例
# listen 443 quic reuseport;
# listen [::]:443 quic reuseport;
# add_header Alt-Svc 'h3=":443"; ma=86400';

# 原有 TCP 监听继续保留
listen 443 ssl;
listen [::]:443 ssl;
```

### 5.4 邮件代理

```bash
grep -En 'mail[[:space:]]*\{|auth_http|protocol[[:space:]]+(smtp|imap|pop3)' "$backup/directives.before"
ss -lntp | grep -E ':(25|110|143|465|587|993|995)[[:space:]]'
```

按实际配置补查自定义端口，并核对监听进程。未启用 `mail` 时跳过。若邮件配置由顶层独立文件完整引入，确认文件中无其他业务后，注释该行，例如：

```nginx
# include /etc/openresty/mail.conf;
```

若直接写在主配置中，则停用完整的 `mail { ... }` 块及内部指令，不要只注释左右括号。不要关闭其他程序的邮件监听或无关 `stream` 服务。

## 6. 检查差异并平滑加载

### 6.1 加载前复核

```bash
openresty -t "${opts[@]}" &&
  openresty -T "${opts[@]}" > "$backup/after.txt" 2> "$backup/after.log" &&
  diff -u "$backup/before.txt" "$backup/after.txt"
```

先确认两次配置检查成功，再看差异。`diff` 返回 1 表示内容不同，不是加载失败；大于 1 表示比较失败。若计划修改却没有差异，或出现未批准的变化，停止并核对目标实例。再按第 3 节同一规则复查：

```bash
cat "$backup/after.log"
show_config "$backup/after.txt" "$pattern" > "$backup/directives.after"
diff -u "$backup/directives.before" "$backup/directives.after"
```

### 6.2 只选一种加载方式

**systemd 托管**：确认 `ExecReload` 对应目标实例后执行。

```bash
openresty -t "${opts[@]}" && systemctl reload "$unit" && systemctl is-active "$unit"
journalctl -u "$unit" --since '5 minutes ago' --no-pager
```

**手动启动**：确认前缀、配置和 PID 文件指向目标实例后执行，不与上面命令重复执行。

```bash
openresty -t "${opts[@]}" && openresty -s reload "${opts[@]}"
```

检查新旧 worker 和实际错误日志。若日志发往 syslog 或 stderr，改查对应日志平台。

```bash
ps --ppid "$master" -o pid,etime,args
grep -n 'error_log' "$backup/directives.after"
# 以下路径仅为示例，按实际 error_log 修改
tail -n 100 /usr/local/openresty/nginx/logs/error.log
```

确认新 worker 启动、旧 worker 排空退出，未出现新增的 `emerg`、配置加载失败或反复异常退出。仅有 `active` 不能证明变更已生效；不要以强制重启代替排错。

## 7. 验收与分批恢复流量

### 7.1 验证 HTTPS、协议和端口

沿用第 4 节变量，对每个变更域名和监听地址建立新连接。仅对已批准的节点执行。

```bash
check_https > "$backup/https.after" && cat "$backup/https.after"
openssl s_client -connect "$node:$port" -servername "$host" \
  -alpn 'h2,http/1.1' -verify_hostname "$host" -verify_return_error </dev/null
curl -V
# curl 支持 HTTP2 时再执行下一条
curl --noproxy '*' --resolve "$host:$port:$node" --http2 \
  --connect-timeout 5 --max-time 15 -sS -o /dev/null \
  -w 'status=%{http_code} protocol=%{http_version}\n' "https://$host:$port$health"
grep -i '^alt-svc:' "$backup/https.after"
ss -lunp > "$backup/udp.after"
ss -lntp > "$backup/tcp.after"
diff -u "$backup/udp.before" "$backup/udp.after"
diff -u "$backup/tcp.before" "$backup/tcp.after"
```

`grep` 无匹配返回 1，需结合请求成功与否判断。按实际变更项逐项验收：

- [ ] HTTP/2：协商为 `http/1.1`，未选中 `h2`，HTTPS 响应符合基线。ALPN 结果为空时不能直接判定通过。
- [ ] HTTP/3：目标进程不再监听相应 QUIC UDP 端口，TCP HTTPS 正常，响应不再公布 `h3`。
- [ ] 邮件：目标实例已释放计划停用的端口，替代入口已完成收发测试。

### 7.2 验证代理路由与业务

使用已知内容稳定、允许读取的测试对象。将路径及预期摘要换成业务提供的值，不能用健康检查代替实际代理测试。

```bash
object_path=/api/test-object
curl --noproxy '*' --resolve "$host:$port:$node" -fsS \
  --connect-timeout 5 --max-time 30 -o "$backup/object.after" \
  "https://$host:$port$object_path" && sha256sum "$backup/object.after"
```

- [ ] 核对对象摘要、实际后端、Host、路径、查询参数、重定向和签名结果。SSI 页面无异常，镜像接收端行为符合变更预期。
- [ ] 对象存储场景在专用测试桶验证上传、下载、分片上传、签名 URL 及 S3 接口，仅清理本次生成的对象。不要把签名 URL 或密钥写入工单。
- [ ] 恢复该节点少量流量，从正常业务入口再次验证 CDN、负载均衡到后端的完整链路。观察至少一个约定窗口，错误率、P95、连接数及 worker 状态正常后再逐批推广。每台节点独立备份。

## 8. 异常回退

**触发条件**：关键接口失败、后端路由错误、worker 异常退出、错误率或延迟超过批准阈值。立即停止放量，摘除异常节点。若尚未 reload，只恢复磁盘文件并校验，不必重新加载。

### 8.1 核对并恢复文件

如已换会话，先按第 2 节恢复 `unit`、`master`、`opts` 等变量，并将 `backup` 设为本节点本次变更的备份目录。**不要重新执行备份步骤**。确认没有并行编辑，逐个检查差异，存在无关改动时手动合并，勿批量覆盖。

```bash
cat "${backup:?请先确认备份目录}/manifest"
while IFS= read -r file; do
  diff -u "$backup/files$file" "$file"
done < "$backup/manifest"
```

确认清单和差异无误后，逐个指定真实路径恢复。以下是一个文件的示例，所有修改文件都要恢复；新增配置应在核对后移出 include 范围。

```bash
file=/usr/local/openresty/nginx/conf/nginx.conf
[[ -f "$backup/files$file" && -f "$file" && ! -L "$file" ]] &&
  cp -a -- "$backup/files$file" "$file" &&
  cmp -- "$backup/files$file" "$file" && printf '已恢复：%s\n' "$file"
```

### 8.2 校验、重新加载与复测

```bash
openresty -t "${opts[@]}" &&
  openresty -T "${opts[@]}" > "$backup/rollback.txt" 2> "$backup/rollback.log" &&
  diff -u "$backup/before.txt" "$backup/rollback.txt"
```

预期无差异，返回码为 0。若已加载过变更，按第 6.2 节选择原方式 reload，再按第 7 节复核变更前的协议、业务和监控基线。回退失败则保持摘流并通知负责人。回退可能重新暴露风险，恢复流量前须确认替代防护或取得风险批准。

## 9. 变更记录与后续升级

| 记录项 | 填写内容 |
| --- | --- |
| 实例 | 节点、域名、端口、OpenResty 构建版本、服务单元 |
| 变更 | 变更单号、实施人、复核人、时间、适用项与跳过原因 |
| 恢复依据 | 本机备份目录、修改及新增文件清单、回退结果 |
| 验收 | 协议、端口、业务用例、错误率及 P95 前后对比、观察时长 |
| 后续 | 补丁版本依据、升级负责人、完成期限、恢复功能计划 |

升级后确认运行进程实际使用已修复的构建，再按业务需要逐项恢复功能并重新验收。备份和测试数据按敏感数据保留策略处置。
