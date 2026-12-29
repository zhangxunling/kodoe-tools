#!/usr/bin/env python3
"""Kodo AK/SK batch helper, Python 3.7+, standard library only.

The exact admin base URL and Authorization header are deployment-specific.
This script defaults to dry-run and never prints secret keys.
"""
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


def load_users(filename):
    with open(filename, encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    if not rows:
        raise ValueError("用户文件为空")
    required = {"app"}
    missing = required - set(rows[0])
    if missing:
        raise ValueError("用户文件缺少列: " + ", ".join(sorted(missing)))
    for number, row in enumerate(rows, 2):
        if not row.get("app", "").strip():
            raise ValueError("第 %d 行 app 不能为空" % number)
        if row.get("key", "").strip() == "" and "key" in row:
            row["key"] = ""
    return rows


def build_url(base, path, params):
    query = urllib.parse.urlencode([(k, v) for k, v in params.items() if v is not None])
    return base.rstrip("/") + path + ("?" + query if query else "")


def request(base, path, method, params=None, body=None, token=None, insecure=False):
    params = params or {}
    url = build_url(base, path, params)
    headers = {"Accept": "application/json, text/plain, */*"}
    if token:
        headers["Authorization"] = token
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    context = None
    if insecure:
        context = ssl._create_unverified_context()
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


def operation(row, args):
    app = row["app"].strip()
    key = row.get("key", "").strip()
    if args.action == "create":
        if args.api == "legacy":
            return "GET", "/newAccess", {"app": app}, None
        return "POST", "/admin/accessKeys/", {}, {"app": app}
    if not key:
        raise ValueError("禁用操作必须提供 key")
    if args.api == "legacy":
        return "GET", "/setKeyState", {"app": app, "key": key, "state": args.state}, None
    return "PUT", "/admin/accessKeys/" + urllib.parse.quote(key, safe=""), {}, {"state": args.state, "uid": row.get("uid") or None}


def main(argv=None):
    parser = argparse.ArgumentParser(description="批量创建或禁用 Kodo 存储用户 AK/SK")
    parser.add_argument("action", choices=("create", "disable"))
    parser.add_argument("users", help="CSV 文件，至少包含 app；disable 还需 key，可选 uid")
    parser.add_argument("--base-url", default=os.environ.get("KODO_ADMIN_URL", ""), help="管理 API 基础地址")
    parser.add_argument("--api", choices=("legacy", "admin"), default="legacy", help="legacy 使用 /newAccess、/setKeyState；admin 使用 /admin/accessKeys")
    parser.add_argument("--state", default="disabled", help="服务端接受的禁用状态值，默认 disabled；以部署文档为准")
    parser.add_argument("--token", default=os.environ.get("KODO_ADMIN_TOKEN", ""), help="Authorization 请求头值；不要写入 CSV")
    parser.add_argument("--execute", action="store_true", help="真正发送请求；默认只预览")
    parser.add_argument("--yes", action="store_true", help="确认批量变更")
    parser.add_argument("--insecure", action="store_true", help="禁用 TLS 证书校验，仅限测试")
    args = parser.parse_args(argv)
    try:
        rows = load_users(args.users)
        if args.action == "disable" and not args.yes:
            raise ValueError("禁用密钥需要 --yes")
        if args.execute and not args.base_url:
            raise ValueError("--execute 必须提供 --base-url 或 KODO_ADMIN_URL")
        if args.execute and args.action == "create" and not args.yes:
            raise ValueError("创建密钥需要 --yes")
        results = []
        for row in rows:
            method, path, params, body = operation(row, args)
            item = {"app": row["app"], "action": args.action, "method": method, "path": path, "params": params, "status": "dry-run"}
            if args.execute:
                status, payload = request(args.base_url, path, method, params, body, args.token, args.insecure)
                item.update({"status_code": status, "result": payload if status < 300 else "request failed"})
                item["status"] = "ok" if status < 300 else "failed"
            results.append(item)
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0 if all(item["status"] in ("dry-run", "ok") for item in results) else 1
    except (OSError, ValueError, urllib.error.URLError) as error:
        print("错误: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
