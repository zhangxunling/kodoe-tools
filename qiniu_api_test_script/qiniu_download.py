#!/usr/bin/env python3
"""Python 3.7+, standard library only.
Configure DOWNLOAD_HOST (bucket-bound download domain), AK and SK.
python3 qiniu_download.py 'object/key' ./local.bin
python3 qiniu_download.py 'object/key' ./local.bin --public
Private download is default. Existing files are never overwritten.
No redirects, retries or resume. SSL_CERT_FILE supports private CA certificates.
"""
import argparse
import base64
import hashlib
import hmac
import http.client
import os
import ssl
import sys
import time
from urllib.parse import quote, urlsplit

AK = ""
SK = ""
DOWNLOAD_HOST = ""
TIMEOUT = 60


def signed_url(url, ak, sk, deadline):
    url += '?e=' + str(deadline)
    digest = hmac.new(sk.encode('utf-8'), url.encode('utf-8'), hashlib.sha1).digest()
    return url + '&token=' + ak + ':' + base64.urlsafe_b64encode(digest).decode('ascii')


def download(key, destination, public=False, expires=3600):
    host = DOWNLOAD_HOST.strip().rstrip('/')
    if not host:
        raise ValueError('请配置 DOWNLOAD_HOST')
    if '://' not in host:
        host = 'https://' + host
    parsed = urlsplit(host)
    if (parsed.scheme not in ('http', 'https') or not parsed.hostname
            or parsed.username is not None or parsed.query or parsed.fragment
            or parsed.path):
        raise ValueError('DOWNLOAD_HOST 必须是无路径和查询参数的下载域名')
    if not key or not 1 <= expires <= 604800:
        raise ValueError('key 不能为空；有效期必须在 1 到 604800 秒之间')
    if not public and (not AK or not SK):
        raise ValueError('私有下载需配置 AK、SK')
    if parsed.scheme == 'http':
        print('警告：HTTP 下载没有传输加密。', file=sys.stderr)
    url = host + '/' + quote(key, safe='/~')
    if not public:
        url = signed_url(url, AK, SK, int(time.time()) + expires)
    target = urlsplit(url)
    conn = (http.client.HTTPSConnection(target.hostname, target.port,
            timeout=TIMEOUT, context=ssl.create_default_context())
            if target.scheme == 'https' else
            http.client.HTTPConnection(target.hostname, target.port, timeout=TIMEOUT))
    created = False
    try:
        conn.request('GET', target.path + ('?' + target.query if target.query else ''),
                     headers={'Accept-Encoding': 'identity'})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError('下载失败：HTTP {}（不自动跳转）'.format(response.status))
        expected = response.getheader('Content-Length')
        expected = int(expected) if expected is not None else None
        size = 0
        with open(destination, 'xb') as output:
            created = True
            while True:
                data = response.read(1024 * 1024)
                if not data:
                    break
                output.write(data)
                size += len(data)
            if expected is not None and size != expected:
                raise ValueError('下载长度与 Content-Length 不一致')
        print('下载完成：{}，{} 字节'.format(destination, size))
    except BaseException:
        if created:
            os.remove(destination)
        raise
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('key', help='完整业务 key，不是下载 URL')
    parser.add_argument('output', help='本地保存路径，父目录需存在，不覆盖已有文件')
    parser.add_argument('--public', action='store_true', help='公开下载，不生成 token')
    parser.add_argument('--expires', type=int, default=3600, help='私有下载有效秒数')
    args = parser.parse_args()
    try:
        download(args.key, args.output, args.public, args.expires)
        return 0
    except (ValueError, OSError, http.client.HTTPException) as exc:
        print('错误：{}'.format(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    sys.exit(main())
