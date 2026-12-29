#!/usr/bin/env python3
"""Qiniu HTTP uploads: direct, v1 and v2. Python 3.7+.

Standard library only. No pip install required.
Configure AK, SK, BUCKET_NAME and UP_HOST below. Never commit real credentials.
Examples:
  python3 qiniu_upload.py direct ./file.bin
  python3 qiniu_upload.py v1 ./file.bin
  python3 qiniu_upload.py v2 ./file.bin
  python3 qiniu_upload.py 直传 ./file.bin
  python3 qiniu_upload.py 分片 ./file.bin

UP_HOST must be the trusted regional upload endpoint, not a CDN.
The object key is the local filename. Existing objects are not overwritten.
Tokens are generated locally with a 24-hour lifetime.
V1 sends each 4 MiB block in one mkblk request (no bput required).
V2 defaults to 4 MiB parts, up to 10000 parts; requires a nonempty file.
No persisted resume state, concurrency or automatic retries.
On ambiguous completion failures, verify the object before uploading again.

CF references:
https://cf.qiniu.io/pages/viewpage.action?pageId=12489046
https://cf.qiniu.io/pages/viewpage.action?pageId=37005617
https://cf.qiniu.io/pages/viewpage.action?pageId=21007954
"""
import argparse
import base64
import hashlib
import hmac
import http.client
import json
import math
import os
import ssl
import sys
import time
import uuid
import zlib
from pathlib import Path
from urllib.parse import quote, urlsplit

AK = ""
SK = ""
BUCKET_NAME = ""
UP_HOST = ""

MIB = 1024 * 1024


def make_upload_token(ak, sk, bucket, key):
    policy = {'scope': f'{bucket}:{key}', 'saveKey': key,
              'deadline': int(time.time()) + 86400, 'insertOnly': 1}
    encoded = encode(json.dumps(policy, ensure_ascii=False, separators=(',', ':')))
    signature = hmac.new(sk.encode('utf-8'), encoded.encode('ascii'), hashlib.sha1).digest()
    return ak + ':' + base64.urlsafe_b64encode(signature).decode('ascii') + ':' + encoded


class UploadError(Exception):
    pass


def encode(value):
    return base64.urlsafe_b64encode(value.encode('utf-8')).decode('ascii')


def policy_from_token(token):
    parts = token.split(':', 2)
    if len(parts) != 3 or not all(parts):
        raise UploadError('仅支持普通三段式 uptoken。')
    try:
        raw = base64.b64decode(parts[2] + '=' * (-len(parts[2]) % 4),
                               altchars=b'-_', validate=True)
        policy = json.loads(raw)
        if not isinstance(policy, dict):
            raise ValueError()
        deadline = policy['deadline']
        if isinstance(deadline, bool) or not isinstance(deadline, (int, float)):
            raise ValueError()
        if not math.isfinite(deadline):
            raise ValueError()
        if not isinstance(policy['scope'], str) or not policy['scope']:
            raise ValueError()
    except (ValueError, KeyError, UnicodeError):
        raise UploadError('uptoken 策略无效，需包含 scope 和秒级 deadline。') from None
    if deadline <= time.time():
        raise UploadError('uptoken 已过期。')
    return policy


def validate_host(host, allow_http=False):
    url = urlsplit(host)
    if (url.scheme not in ('https', 'http') or not url.netloc or
            url.username or url.password or url.query or url.fragment or
            url.path not in ('', '/')):
        raise UploadError('--host 必须是无路径、无凭据的上传服务 URL。')
    if url.scheme == 'http' and not allow_http:
        raise UploadError('默认要求 HTTPS；可信私有环境可显式使用 --allow-http。')
    return host.rstrip('/')


class Uploader:
    def __init__(self, session, host, token, timeout=120):
        self.session = session
        self.host = host
        self.token = token
        self.timeout = timeout

    def request(self, method, path, *, auth=True, **kwargs):
        headers = dict(kwargs.pop('headers', {}))
        body = kwargs.pop('data', b'')
        if 'json' in kwargs:
            body = json.dumps(kwargs.pop('json'), ensure_ascii=False).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        if auth:
            headers['Authorization'] = 'UpToken ' + self.token
            print(f'{method} {path}\nAuthorization: {headers["Authorization"]}', file=sys.stderr)
        if isinstance(body, bytes):
            headers['Content-Length'] = str(len(body))
        elif 'Content-Length' not in headers:
            raise UploadError('流式请求必须提供 Content-Length。')
        url = urlsplit(self.host)
        connection = None
        try:
            if url.scheme == 'https':
                context = ssl.create_default_context()
                connection = http.client.HTTPSConnection(
                    url.hostname, url.port, timeout=10, context=context)
            else:
                connection = http.client.HTTPConnection(url.hostname, url.port, timeout=10)
            connection.connect()
            connection.sock.settimeout(self.timeout)
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            if not 200 <= response.status < 300:
                reqid = response.getheader('X-Reqid', '').replace(self.token, '[REDACTED]')
                raise UploadError(f'HTTP {response.status}, X-Reqid={reqid}；'
                                  '未输出响应正文以避免泄露凭证。请结合服务日志排查。')
            raw = response.read(4 * MIB + 1)
            if len(raw) > 4 * MIB:
                raise UploadError('服务端响应超过 4 MiB 限制。')
            if method == 'DELETE' and not raw.strip():
                return {}
            try:
                return json.loads(raw.decode('utf-8'))
            except (ValueError, UnicodeError):
                raise UploadError('服务端返回非 JSON；请核实 returnBody、回调和上传结果。') from None
        except ssl.SSLError:
            raise UploadError('TLS 校验或握手失败；检查系统 CA、证书域名及 TLS 支持。'
                              '私有 CA 可通过 SSL_CERT_FILE 指定，勿关闭证书验证。') from None
        except (OSError, http.client.HTTPException):
            raise UploadError('网络请求失败；服务端可能已接收数据，请核实后再重试。') from None
        finally:
            if connection is not None:
                connection.close()

    def direct(self, path, key, mime):
        boundary = 'qiniu-' + uuid.uuid4().hex
        prefix = bytearray()
        fields = [('token', self.token)]
        if key is not None:
            fields.append(('key', key))
        for name, value in fields:
            prefix.extend(('--' + boundary + '\r\nContent-Disposition: form-data; '
                           'name="' + name + '"\r\n\r\n' + value + '\r\n').encode('utf-8'))
        filename = (path.name.replace('%', '%25').replace('"', '%22')
                    .replace('\r', '%0D').replace('\n', '%0A').replace('\\', '%5C'))
        content_type = mime or 'application/octet-stream'
        if '\r' in content_type or '\n' in content_type:
            raise UploadError('非法 MIME 类型。')
        prefix.extend(('--' + boundary + '\r\nContent-Disposition: form-data; '
                       'name="file"; filename="' + filename + '"\r\nContent-Type: '
                       + content_type + '\r\n\r\n').encode('utf-8'))
        suffix = ('\r\n--' + boundary + '--\r\n').encode('ascii')
        print('POST /\nmultipart token: ' + self.token, file=sys.stderr)
        with path.open('rb') as source:
            size = os.fstat(source.fileno()).st_size

            def chunks():
                yield bytes(prefix)
                remaining = size
                while remaining:
                    block = source.read(min(MIB, remaining))
                    if not block:
                        raise UploadError('源文件在上传时被截断。')
                    remaining -= len(block)
                    yield block
                if source.read(1):
                    raise UploadError('源文件在上传时增长。')
                yield suffix

            return self.request('POST', '/', auth=False, data=chunks(), headers={
                'Content-Type': 'multipart/form-data; boundary=' + boundary,
                'Content-Length': str(len(prefix) + size + len(suffix))})

    def v1(self, path, key, mime):
        size = path.stat().st_size
        contexts = []
        with path.open('rb') as source:
            while True:
                block = source.read(4 * MIB)
                if not block:
                    break
                result = self.request('POST', f'/mkblk/{len(block)}', data=block,
                                      headers={'Content-Type': 'application/octet-stream'})
                if (not isinstance(result, dict) or not result.get('ctx') or
                        result.get('offset') != len(block) or
                        result.get('crc32') != (zlib.crc32(block) & 0xffffffff)):
                    raise UploadError('V1 分块响应或 CRC32/offset 校验失败。')
                contexts.append(result['ctx'])
                print(f'V1 已上传 {len(contexts)} 块', file=sys.stderr)
        endpoint = f'/mkfile/{size}'
        if key is not None:
            endpoint += '/key/' + encode(key)
        endpoint += '/fname/' + encode(path.name)
        if mime:
            endpoint += '/mimeType/' + encode(mime)
        return self.request('POST', endpoint, data=','.join(contexts).encode('ascii'),
                            headers={'Content-Type': 'text/plain'})

    def v2(self, path, bucket, key, mime, part_size):
        size = path.stat().st_size
        if size == 0:
            raise UploadError('V2 示例不上传空文件，请使用 direct 模式。')
        if math.ceil(size / part_size) > 10000:
            raise UploadError('文件超过当前 4 MiB 分片配置支持的 10000 片上限。')
        obj = encode(key) if key is not None else '~'
        root = f'/buckets/{quote(bucket, safe="")}/objects/{obj}/uploads'
        init = self.request('POST', root, data=b'')
        if not isinstance(init, dict) or not isinstance(init.get('uploadId'), str) or not init['uploadId']:
            raise UploadError('V2 初始化响应缺少 uploadId。')
        endpoint = root + '/' + quote(init['uploadId'], safe='')
        parts = []
        completing = False
        try:
            with path.open('rb') as source:
                while True:
                    block = source.read(part_size)
                    if not block:
                        break
                    number = len(parts) + 1
                    digest = hashlib.md5(block).hexdigest()
                    result = self.request('PUT', endpoint + '/' + str(number), data=block,
                                          headers={'Content-Type': 'application/octet-stream'})
                    if (not isinstance(result, dict) or not result.get('etag') or
                            str(result.get('md5', '')).lower() != digest):
                        raise UploadError('V2 分片响应或 MD5 校验失败。')
                    parts.append({'partNumber': number, 'etag': result['etag']})
                    print(f'V2 已上传 {number} 片', file=sys.stderr)
            body = {'parts': parts, 'fname': path.name}
            if mime:
                body['mimeType'] = mime
            completing = True
            return self.request('POST', endpoint, json=body)
        except (Exception, KeyboardInterrupt):
            if not completing:
                try:
                    self.request('DELETE', endpoint, data=b'')
                except Exception:
                    print('V2 清理请求未确认成功；残留分片需由服务端过期清理。', file=sys.stderr)
            else:
                print('V2 完成结果未确认；请检查对象或日志，不自动重试或删除。', file=sys.stderr)
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('mode', choices=['direct', 'multipart', 'v1', 'v2', '直传', '分片'])
    parser.add_argument('file', type=Path)
    args = parser.parse_args()
    try:
        if not all(isinstance(value, str) and value.strip()
                   for value in (AK, SK, BUCKET_NAME, UP_HOST)):
            raise UploadError('请先在脚本顶部填写 AK、SK、BUCKET_NAME 和 UP_HOST。')
        if ':' in BUCKET_NAME or BUCKET_NAME != BUCKET_NAME.strip():
            raise UploadError('BUCKET_NAME 必须是空间名，不包含 key 或首尾空格。')
        args.file = args.file.expanduser()
        if not args.file.is_file():
            raise UploadError('输入必须是可读的普通文件。')
        host = UP_HOST.strip()
        if '://' not in host:
            host = 'https://' + host
        host = validate_host(host, allow_http=True)
        if host.startswith('http://'):
            print('警告：HTTP 会明文传输上传凭证和文件，仅用于可信网络。', file=sys.stderr)
        key = args.file.name
        token = make_upload_token(AK, SK, BUCKET_NAME, key)
        client = Uploader(None, host, token)
        if args.mode in ('direct', '直传'):
            result = client.direct(args.file, key, None)
        elif args.mode == 'v1':
            result = client.v1(args.file, key, None)
        else:
            result = client.v2(args.file, BUCKET_NAME, key, None, 4 * MIB)
        print(json.dumps(result, ensure_ascii=False, indent=2).replace(token, '[REDACTED]'))
        return 0
    except (UploadError, OSError) as exc:
        print(f'上传失败: {exc}', file=sys.stderr)
    except KeyboardInterrupt:
        print('上传已中断；请确认服务端状态。', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
