#!/usr/bin/env python3
"""Batch update Kodo event-notification callback URLs (Python 3.7+, stdlib only)."""
import argparse
import csv
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT = 30
MAX_RESPONSE = 8 * 1024 * 1024


def load_rows(filename):
    with open(filename, encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        required = {"bucket", "name", "callback_url"}
        fields = set(reader.fieldnames or [])
        missing = required - fields
        if missing:
            raise ValueError("CSV 缺少列: " + ", ".join(sorted(missing)))
        rows = []
        seen = set()
        for number, row in enumerate(reader, 2):
            bucket = (row.get("bucket") or "").strip()
            name = (row.get("name") or "").strip()
            callback_url = (row.get("callback_url") or "").strip()
            if not bucket or not name or not callback_url:
                raise ValueError("CSV 第 %d 行 bucket、name、callback_url 均不能为空" % number)
            if len(name) >= 50 or not all(ch.isalnum() or ch == "_" for ch in name):
                raise ValueError("CSV 第 %d 行 name 必须少于 50 个字符，且只含字母、数字、下划线" % number)
            parsed = urllib.parse.urlsplit(callback_url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ValueError("CSV 第 %d 行 callback_url 必须是完整的 HTTP/HTTPS URL" % number)
            identity = (bucket, name)
            if identity in seen:
                raise ValueError("CSV 第 %d 行 bucket + name 重复" % number)
            seen.add(identity)
            events = [value.strip() for value in (row.get("events") or "").split(",") if value.strip()]
            rows.append({"bucket": bucket, "name": name, "callback_url": callback_url, "events": events})
    if not rows:
        raise ValueError("CSV 文件没有数据")
    return rows


def request(base_url, path, method, params, body, token, insecure=False, form=False):
    query = urllib.parse.urlencode(params or {}, doseq=True)
    url = base_url.rstrip("/") + path
    headers = {"Accept": "application/json, text/plain, */*"}
    if token:
        headers["Authorization"] = token
    data = None
    if form:
        data = query.encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif query:
        url += "?" + query
    context = ssl._create_unverified_context() if insecure else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=context) as response:
            raw = response.read(MAX_RESPONSE + 1)
            status = response.getcode()
    except urllib.error.HTTPError as error:
        raw = error.read(MAX_RESPONSE + 1)
        status = error.code
    if len(raw) > MAX_RESPONSE:
        raise ValueError("响应超过 8 MiB")
    text = raw.decode("utf-8", "replace")
    try:
        payload = json.loads(text) if text else None
    except ValueError:
        payload = text
    return status, payload


def operation(row, api):
    bucket = urllib.parse.quote(row["bucket"], safe="")
    name = urllib.parse.quote(row["name"], safe="")
    callback_url = row["callback_url"]
    events = row.get("events") or ["put"]
    if api == "new":
        return "PUT", "/buckets/%s/events/%s" % (bucket, name), {}, {
            "name": row["name"],
            "events": events,
            "callbackURLs": [callback_url],
        }
    return "POST", "/events/update", {
        "bucket": row["bucket"],
        "name": row["name"],
        "event": events,
        "callbackURL": callback_url,
    }, None


def main(argv=None):
    parser = argparse.ArgumentParser(description="批量修改 Kodo 文件事件通知回调 URL")
    parser.add_argument("csv_file", help="CSV: bucket,name,callback_url；可选 events（逗号分隔）")
    parser.add_argument("--api", choices=("old", "new"), default="new", help="new: PUT /buckets/{bucket}/events/{name}；old: POST /events/update")
    parser.add_argument("--base-url", default=os.environ.get("KODO_API_URL", ""), help="Kodo API 服务基础 URL；也可用 KODO_API_URL")
    parser.add_argument("--token", default=os.environ.get("KODO_API_TOKEN", ""), help="Authorization 请求头值；也可用 KODO_API_TOKEN")
    parser.add_argument("--execute", action="store_true", help="真正发送修改请求；默认仅预览")
    parser.add_argument("--yes", action="store_true", help="确认批量修改")
    parser.add_argument("--insecure", action="store_true", help="禁用 TLS 校验，仅限测试")
    args = parser.parse_args(argv)
    try:
        rows = load_rows(args.csv_file)
        if args.execute and not args.yes:
            raise ValueError("实际修改需要同时指定 --execute --yes")
        if args.execute and not args.base_url:
            raise ValueError("执行时必须提供 --base-url 或设置 KODO_API_URL")
        results = []
        for row in rows:
            method, path, params, body = operation(row, args.api)
            item = {
                "bucket": row["bucket"],
                "name": row["name"],
                "callback_url": row["callback_url"],
                "events": row["events"],
                "method": method,
                "path": path,
                "status": "dry-run",
            }
            if args.execute:
                status, payload = request(
                    args.base_url,
                    path,
                    method,
                    params,
                    body,
                    args.token,
                    args.insecure,
                    form=args.api == "old",
                )
                item["status_code"] = status
                item["result"] = payload if status < 300 else "request failed"
                item["status"] = "ok" if status < 300 else "failed"
            results.append(item)
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0 if all(item["status"] in ("dry-run", "ok") for item in results) else 1
    except (OSError, ValueError, urllib.error.URLError) as error:
        print("错误: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
