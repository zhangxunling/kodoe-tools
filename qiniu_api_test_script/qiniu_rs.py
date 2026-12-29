#!/usr/bin/env python3
"""Python 3.7+, standard library only. Configure AK, SK, BUCKET_NAME, RS_HOST.
python3 qiniu_rs.py stat 'object/key'
python3 qiniu_rs.py chgm 'object/key' --mime image/jpeg --meta source=test
python3 qiniu_rs.py deleteAfterDays 'object/key' 30
python3 qiniu_rs.py delete 'object/key' --yes
python3 qiniu_rs.py batch ./operations.json --yes
Batch JSON example:
[{"op":"stat","key":"a.txt"},{"op":"chgm","key":"b.txt","mime":"text/plain","metadata":{"source":"test"}}]
Other batch examples: {"op":"deleteAfterDays","key":"a.txt","days":30},
{"op":"delete","key":"a.txt"}. All entries use BUCKET_NAME.
AUTH_SCHEME supports Qiniu (default) or legacy QBox. No redirects or retries.
SSL_CERT_FILE supports private CA certificates. Never commit real credentials.
"""
import argparse
import base64
import datetime
import hashlib
import hmac
import http.client
import json
import re
import ssl
import sys
from urllib.parse import urlencode, urlsplit

AK = ""
SK = ""
BUCKET_NAME = ""
RS_HOST = ""
AUTH_SCHEME = "Qiniu"
TIMEOUT = 60
MAX_RESPONSE = 8 * 1024 * 1024


def encode(value):
    return base64.urlsafe_b64encode(value.encode('utf-8')).decode('ascii')


def operation(item):
    if not isinstance(item, dict):
        raise ValueError('每项操作必须是 JSON 对象')
    name, key = item.get('op'), item.get('key')
    if name not in ('stat', 'chgm', 'deleteAfterDays', 'delete'):
        raise ValueError('不支持的操作')
    if not isinstance(key, str) or not key:
        raise ValueError('key 必须为非空字符串')
    path = '/' + name + '/' + encode(BUCKET_NAME + ':' + key)
    if name == 'deleteAfterDays':
        days = item.get('days')
        if type(days) is not int or days < 0:
            raise ValueError('days 必须是非负整数，0 表示取消过期删除')
        path += '/' + str(days)
    if name == 'chgm':
        mime, metadata = item.get('mime'), item.get('metadata', {})
        if not isinstance(metadata, dict):
            raise ValueError('metadata 必须为对象')
        if mime is None and not metadata:
            raise ValueError('chgm 至少提供 mime 或 metadata')
        if mime is not None:
            if not isinstance(mime, str):
                raise ValueError('mime 必须是字符串')
            path += '/mime/' + encode(mime)
        for name, value in metadata.items():
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,50}', name) or not isinstance(value, str):
                raise ValueError('元数据名称或值格式错误')
            path += '/x-qn-meta-' + name + '/' + encode(value)
    return path


def authorization(method, path, host, headers, body):
    content_type = headers['Content-Type']
    if AUTH_SCHEME == 'Qiniu':
        text = method + ' ' + path + '\nHost: ' + host
        text += '\nContent-Type: ' + content_type
        text += '\nX-Qiniu-Date: ' + headers['X-Qiniu-Date'] + '\n\n'
        payload = text.encode('utf-8') + body
    elif AUTH_SCHEME == 'QBox':
        payload = (path + '\n').encode('utf-8') + body
    else:
        raise ValueError('AUTH_SCHEME 仅支持 Qiniu 或 QBox')
    digest = hmac.new(SK.encode('utf-8'), payload, hashlib.sha1).digest()
    return AUTH_SCHEME + ' ' + AK + ':' + base64.urlsafe_b64encode(digest).decode('ascii')


def request(method, path, body=b''):
    if not all((AK, SK, BUCKET_NAME, RS_HOST)):
        raise ValueError('请配置 AK、SK、BUCKET_NAME、RS_HOST')
    host = RS_HOST.strip().rstrip('/')
    if '://' not in host:
        host = 'https://' + host
    target = urlsplit(host)
    if (target.scheme not in ('http', 'https') or not target.hostname
            or target.username is not None or target.path or target.query or target.fragment):
        raise ValueError('RS_HOST 必须是不含路径和查询参数的服务地址')
    if target.scheme == 'http':
        print('警告：HTTP 请求没有传输加密。', file=sys.stderr)
    headers = {'Host': target.netloc, 'Content-Type': 'application/x-www-form-urlencoded',
               'Content-Length': str(len(body))}
    if AUTH_SCHEME == 'Qiniu':
        headers['X-Qiniu-Date'] = datetime.datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')
    headers['Authorization'] = authorization(method, path, target.netloc, headers, body)
    conn = (http.client.HTTPSConnection(target.hostname, target.port, timeout=TIMEOUT,
            context=ssl.create_default_context()) if target.scheme == 'https' else
            http.client.HTTPConnection(target.hostname, target.port, timeout=TIMEOUT))
    try:
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise ValueError('响应超过 8 MiB 限制')
        print('HTTP {}'.format(response.status))
        if raw:
            try:
                data = json.loads(raw.decode('utf-8'))
            except (ValueError, UnicodeError):
                raise ValueError('服务端返回非 JSON 响应，不输出原始正文')
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            data = None
        if response.status != 200:
            return 1
        if path == '/batch':
            if not isinstance(data, list):
                raise ValueError('batch 响应不是数组')
            if any(not isinstance(item, dict) or item.get('code') != 200 for item in data):
                return 1
        return 0
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('stat').add_argument('key')
    chgm = sub.add_parser('chgm')
    chgm.add_argument('key')
    chgm.add_argument('--mime')
    chgm.add_argument('--meta', action='append', default=[], metavar='NAME=VALUE')
    expiry = sub.add_parser('deleteAfterDays')
    expiry.add_argument('key')
    expiry.add_argument('days', type=int)
    delete = sub.add_parser('delete')
    delete.add_argument('key')
    delete.add_argument('--yes', action='store_true', help='确认不可逆删除')
    batch = sub.add_parser('batch')
    batch.add_argument('file', help='UTF-8 JSON 操作数组，最多 1000 项')
    batch.add_argument('--yes', action='store_true', help='确认批量修改或删除')
    args = parser.parse_args()
    try:
        if args.command == 'batch':
            with open(args.file, encoding='utf-8-sig') as source:
                items = json.load(source)
            if not isinstance(items, list) or not 1 <= len(items) <= 1000:
                raise ValueError('batch 必须包含 1 到 1000 项')
            paths = [operation(item) for item in items]
            if any(item['op'] != 'stat' for item in items) and not args.yes:
                raise ValueError('批量修改或删除需添加 --yes')
            body = urlencode([('op', path) for path in paths]).encode('ascii')
            return request('POST', '/batch', body)
        item = {'op': args.command, 'key': args.key}
        if args.command == 'delete' and not args.yes:
            raise ValueError('删除不可逆，请添加 --yes 确认')
        if args.command == 'deleteAfterDays':
            item['days'] = args.days
        if args.command == 'chgm':
            item['mime'] = args.mime
            item['metadata'] = {}
            for value in args.meta:
                if '=' not in value:
                    raise ValueError('--meta 格式应为 NAME=VALUE')
                name, value = value.split('=', 1)
                item['metadata'][name] = value
        path = operation(item)
        return request('GET' if args.command == 'stat' else 'POST', path)
    except (ValueError, OSError, http.client.HTTPException) as exc:
        print('错误：{}'.format(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    sys.exit(main())
