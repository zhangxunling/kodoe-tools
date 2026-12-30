# Nginx 五项安全漏洞临时缓解与回退 SOP

[返回工具索引](../README.md)

**适用范围**：暂时无法升级的自管 Linux Nginx 节点。本文按 systemd 服务 `nginx`、配置目录 `/etc/nginx`、root 权限和 Bash 编写。容器、Ingress 或配置中心托管的实例应修改配置源并按原发布流程回退，避免直接修改生成文件。

**优先升级**：[Nginx 官方安全公告](https://nginx.org/en/security_advisories.html)列出的这五项修复起点为稳定分支 1.30.7、主线分支 1.31.9。优先使用仍受支持且包含后续补丁的版本。发行版回移补丁、OpenResty、NGINX Plus 和定制构建以供应商公告为准。临时缓解不等于补丁修复。

## 1. 选择变更项

| 公告 | 临时措施 | 需要先确认的业务 |
| --- | --- | --- |
| CVE-2026-123007、CVE-2026-123633 | 禁用客户端 HTTP/2，保留 HTTPS | 原生 gRPC 依赖 HTTP/2；未迁移前不要直接关闭 |
| CVE-2026-123634 | 改用固定代理主机名，或停用相关 SSI、Mirror 子请求 | 动态路由、DNS 切换、页面拼装、流量镜像 |
| CVE-2026-121810 | 移除 QUIC 监听及 HTTP/3 发布信息 | 确认客户端可回退至 TCP HTTPS |
| CVE-2026-113425 | 停用邮件代理 | SMTP、IMAP、POP3 先切流或安排维护窗口 |

只改实际启用且已获批准的功能。不能接受业务降级时，停止该项配置变更，改走补丁升级或迁移方案。

## 2. 核对实例并备份

1. 记录变更单号、节点、域名、端口、负责人和回退人。记录正常时的响应码、错误率、P95 延迟、连接数和告警阈值。确认剩余节点容量足够，再从负载均衡摘除一台并等待连接排空。单节点需先确认维护窗口。
2. 核对实际运行的二进制、服务启动参数和配置路径。若使用自定义 `-c`、`-p`，后续检查也必须使用同一组参数。

```bash
systemctl show nginx -p ExecStart -p ExecReload
nginx -V 2>&1
nginx -t
```

3. 原配置检查失败时停止操作。以下命令在同一个 root Bash 会话执行；任一步失败都不要继续变更。

```bash
umask 077
backup=$(mktemp -d /root/nginx-change.XXXXXXXX) &&
  cp -a /etc/nginx "$backup/nginx" &&
  nginx -T > "$backup/before.txt" 2>&1 &&
  printf '备份目录：%s\n' "$backup"
```

4. 在本机查看 `less "$backup/before.txt"`，按文件标记核对主配置、所有 include、共享监听及父子级继承。`nginx -T` 展示磁盘配置，不保证与运行中进程一致。另行备份目录外的 include 和软链接目标，记录实际修改文件与备份路径。备份可能包含凭据，不要上传 Git 或粘贴到工单。

## 3. 按需修改配置

### 3.1 HTTP/2

- 旧语法：将 `listen 443 ssl http2;` 改为 `listen 443 ssl;`，IPv6 同理。只移除 `http2`，其他监听参数保持不变。
- 独立指令：将已存在的 `http2 on;` 改为 `http2 off;`。检查 `http` 和各 `server` 层级，避免父级继承或子级重新开启。旧版本不要新增不支持的指令。
- 覆盖同一地址和端口上的所有相关虚拟主机。不要移除 TLS 证书或改用明文 HTTP。`proxy_http_version` 控制上游协议，不能代替关闭客户端 HTTP/2。

### 3.2 动态代理、SSI 与 Mirror

按 [F5 公告](https://my.f5.com/manage/s/article/K000163925)核对代理主机名变量及 SSI 或 Mirror 子请求对同一名称的解析。仅 URI 中存在变量不等于主机名动态变化。

**固定后端示例**：当原配置 `proxy_pass http://$backend;` 始终指向同一个后端时，可在 `http` 层增加下列组。示例域名和端口须换成真实后端。

```nginx
upstream backend_api {
    server backend.example.com:8080;
}
```

在原 `location` 中仅将代理行改为 `proxy_pass http://backend_api;`。核对原有 URI 拼接、查询参数、Host、HTTPS 上游 SNI 和 DNS 刷新策略。默认 Host 可能变成组名；若上游按域名路由，应显式保留原业务 Host。不要将多租户路由直接改成单一后端。

**保留动态路由时**：经业务确认后，将相关 `ssi on;` 改为 `ssi off;`，将同一作用域内相关 `mirror /路径;` 全部替换成一条 `mirror off;`，检查子级覆盖。不要全局删除 `resolver`。无法停用相关子请求时优先升级。

### 3.3 HTTP/3 与 QUIC

1. 移除相关 IPv4、IPv6 的整条 QUIC 监听，例如 `listen 443 quic reuseport;`。不要只删 `quic` 关键词，以免产生重复 TCP 监听。
2. 保留原有 TCP `listen ... ssl;`。对支持该模块的实例，将已启用的 `http3 on;` 改为 `http3 off;`。
3. 从 `Alt-Svc` 中移除 `h3` 通告，保留其他必要条目。若通告来自上游、CDN 或负载均衡，分别确认对应入口的策略。

### 3.4 邮件代理

确认流量已迁移后，停用顶层完整的 `mail { ... }` 块，或注释仅引入该块的 `include`。不要只注释开始和结束行，也不要关闭无关的 `stream`、HTTP 服务。未启用邮件代理时跳过。

## 4. 灰度加载

```bash
nginx -t && nginx -T > "$backup/after.txt" 2>&1 &&
  diff -u "$backup/before.txt" "$backup/after.txt"
```

`diff` 返回 1 表示有差异。确认差异仅包含批准项；配置报错、出现意外差异或 `diff` 返回值大于 1 时停止。确认无误后执行：

```bash
systemctl reload nginx && systemctl is-active nginx
journalctl -u nginx --since '5 minutes ago' --no-pager
ps -C nginx -o pid,ppid,etime,args
```

同时检查实例的 `error_log`。确认新 worker 正常启动、旧 worker 排空退出；仅看到 `active` 不代表新配置已生效。不要用强制重启代替排错。

## 5. 验收与放量

用真实业务域名、灰度节点地址和已知正常的只读路径替换示例。以下命令保留 Host、SNI 和证书校验，绕开负载均衡；内网 CA 请指定受信任的 CA 文件。对每个相关入口重复验证。

```bash
host=service.example.com
node=192.0.2.10
openssl s_client -connect "$node:443" -servername "$host" -alpn h2,http/1.1 </dev/null
curl --noproxy '*' --resolve "$host:443:$node" -sS -D - -o /dev/null "https://$host/health"
ss -lunp
ss -lntp
```

- [ ] HTTP/2：新连接协商为 `http/1.1`，未协商出 `h2`，HTTPS 响应符合基线。若没有 ALPN 结果，另用支持 HTTP/2 的客户端复核，不凭空输出判定通过。
- [ ] HTTP/3：目标 Nginx 的 QUIC UDP 监听已消失，TCP HTTPS 仍正常，响应不再通告 `h3`。
- [ ] 代理：按域名和路径核对实际后端、响应内容、重定向与签名请求。确认 SSI 页面及镜像行为符合批准的降级预期。
- [ ] 邮件：原节点不再提供已停用的邮件监听，替代入口的收发测试通过。
- [ ] 对象存储场景：在测试桶验证上传、下载、分片上传、签名 URL 和 S3 接口，核对内容后清理测试对象。
- [ ] 小流量恢复该节点，观察至少一个约定监控窗口；错误率、P95、连接数和 worker 状态符合基线后再逐批推广。入口有 CDN 或负载均衡时，另验外部业务链路。

## 6. 回退与收尾

出现路由错误、关键接口失败、worker 异常退出或触发约定告警阈值，立即停止放量并摘除异常节点。确认没有并行变更后，按清单逐个恢复原文件。以下仅示例恢复一个普通文件，软链接和外部配置按实际备份位置处理。

```bash
rel=conf.d/example.conf
cp -a -- "${backup:?请先确认备份路径}/nginx/$rel" "/etc/nginx/$rel"
```

移除本次新增且已确认不再需要的配置文件。全部恢复后执行 `nginx -t && systemctl reload nginx`，复查日志、业务和监控。若恢复失败，保持摘流并升级处置。回退可能重新暴露风险，恢复流量前须确认替代防护或获得风险批准。

在变更单记录各节点的适用项、变更前后版本、备份路径、验收结果、异常及回退情况。指定补丁升级负责人和期限；升级后确认运行进程已使用修复版本，再按业务需要逐项恢复功能并重新验收。
