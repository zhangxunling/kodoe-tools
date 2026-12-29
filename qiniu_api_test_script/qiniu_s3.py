#!/usr/bin/env python3
"""S3 REST examples, Python 3.7+, standard library only.
Configure AK, SK, BUCKET_NAME, ENDPOINT, REGION below.
ENDPOINT is the service origin WITHOUT bucket, path or query.
ADDRESSING_STYLE: path (compatible storage) or virtual (bucket.endpoint).
SESSION_TOKEN is optional for temporary credentials.

Commands:
  python3 qiniu_s3.py put ./file.bin --key 'business/key'
  python3 qiniu_s3.py multipart ./large.bin --key 'business/key' --part-size 64
  python3 qiniu_s3.py get 'business/key' /tmp
  python3 qiniu_s3.py head 'business/key'
  python3 qiniu_s3.py list --prefix 'business/'
  python3 qiniu_s3.py delete 'business/key' --yes

put defaults to basename and If-None-Match: *; --overwrite permits replacement.
get accepts an existing directory or full file path; never overwrites local files.
list returns one page with NextContinuationToken; pass --token for next page.
Delete without versionId may create a delete marker in versioned buckets.
multipart uses CreateMultipartUpload, UploadPart, CompleteMultipartUpload and AbortMultipartUpload;
part size is in MiB, 5 MiB minimum, and the last part may be smaller. Ctrl-C aborts the upload.
No resume, retries, redirects, proxy environment support or S3 Express.
Uploads are read twice (SHA256 then streaming); do not modify the source file.
HTTPS verifies certificates; SSL_CERT_FILE can specify a private CA.
References:
https://docs.aws.amazon.com/AmazonS3/latest/API/API_PutObject.html
https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html
https://docs.aws.amazon.com/AmazonS3/latest/API/API_HeadObject.html
https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectsV2.html
https://docs.aws.amazon.com/AmazonS3/latest/API/API_DeleteObject.html
https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_sigv-create-signed-request.html
"""
import argparse
import datetime
import hashlib
import html
import hmac
import http.client
import io
import json
import mimetypes
import os
import re
import ssl
import sys
import xml.etree.ElementTree as ET
from urllib.parse import quote, unquote, urlsplit

AK = ''
SK = ''
BUCKET_NAME = ''
ENDPOINT = ''
REGION = ''
ADDRESSING_STYLE = 'path'
SESSION_TOKEN = ''
TIMEOUT = 60
CHUNK = 1024 * 1024
MAX_RESPONSE = 8 * CHUNK


def signature(method, path, query, headers, payload_hash, timestamp):
    headers = {k.lower(): ' '.join(v.split()) for k, v in headers.items()}
    headers['x-amz-date'] = timestamp
    headers['x-amz-content-sha256'] = payload_hash
    if SESSION_TOKEN:
        headers['x-amz-security-token'] = SESSION_TOKEN
    names = ';'.join(sorted(headers))
    canonical_headers = ''.join(k + ':' + headers[k] + '\n' for k in sorted(headers))
    canonical = '\n'.join((method, path, query, canonical_headers, names, payload_hash))
    scope = timestamp[:8] + '/' + REGION + '/s3/aws4_request'
    text = '\n'.join(('AWS4-HMAC-SHA256', timestamp, scope,
                      hashlib.sha256(canonical.encode('utf-8')).hexdigest()))
    key = ('AWS4' + SK).encode('utf-8')
    for part in (timestamp[:8], REGION, 's3', 'aws4_request'):
        key = hmac.new(key, part.encode('utf-8'), hashlib.sha256).digest()
    value = hmac.new(key, text.encode('utf-8'), hashlib.sha256).hexdigest()
    headers['authorization'] = ('AWS4-HMAC-SHA256 Credential=' + AK + '/' + scope
                                + ', SignedHeaders=' + names + ', Signature=' + value)
    return headers


def address(key, params):
    endpoint = ENDPOINT.strip().rstrip('/')
    if '://' not in endpoint:
        endpoint = 'https://' + endpoint
    url = urlsplit(endpoint)
    if (url.scheme not in ('https', 'http') or not url.hostname or url.path
            or url.query or url.fragment or url.username is not None):
        raise ValueError('ENDPOINT 必须为无 bucket、路径或参数的服务地址')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]{0,62}', BUCKET_NAME):
        raise ValueError('bucket 名称格式错误')
    if ADDRESSING_STYLE == 'path':
        host, path = url.netloc, '/' + BUCKET_NAME + '/' + key
    elif ADDRESSING_STYLE == 'virtual':
        if ':' in url.hostname or re.fullmatch(r'[0-9.]+', url.hostname):
            raise ValueError('virtual 模式需要域名 endpoint，不支持 IP')
        host, path = BUCKET_NAME + '.' + url.netloc, '/' + key
    else:
        raise ValueError('ADDRESSING_STYLE 必须为 path 或 virtual')
    path = quote(path, safe='/~')
    query = '&'.join(k + '=' + v for k, v in sorted(
        (quote(str(k), safe='~'), quote(str(v), safe='~')) for k, v in params))
    return url.scheme, host, path, query


def xml_root(raw):
    if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
        raise ValueError('拒绝包含 DTD 或 ENTITY 的 XML')
    root = ET.fromstring(raw)
    for node in root.iter():
        node.tag = node.tag.rsplit('}', 1)[-1]
    return root


def request(method, key='', params=(), source=None, output=None, extra=None,
            allowed_status=(200, 204)):
    if not all((AK, SK, BUCKET_NAME, ENDPOINT, REGION)):
        raise ValueError('请配置 AK、SK、BUCKET_NAME、ENDPOINT、REGION')
    scheme, host, path, query = address(key, params)
    headers = {'host': host}
    headers.update(extra or {})
    body_hash = hashlib.sha256()
    size = 0
    if source is not None:
        while True:
            block = source.read(CHUNK)
            if not block:
                break
            size += len(block)
            body_hash.update(block)
        if size > 5 * 1024 ** 3:
            raise ValueError('本脚本单次上传限制为 5 GiB，大文件请使用分片上传工具')
        source.seek(0)
    stamp = datetime.datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')
    headers = signature(method, path, query, headers, body_hash.hexdigest(), stamp)
    headers['content-length'] = str(size)
    target = urlsplit(scheme + '://' + host)
    if scheme == 'http':
        print('警告：HTTP 无传输加密。', file=sys.stderr)
    conn = (http.client.HTTPSConnection(target.hostname, target.port, timeout=TIMEOUT,
            context=ssl.create_default_context()) if scheme == 'https' else
            http.client.HTTPConnection(target.hostname, target.port, timeout=TIMEOUT))
    created = False
    try:
        conn.putrequest(method, path + ('?' + query if query else ''),
                        skip_host=True, skip_accept_encoding=True)
        for name, value in headers.items():
            conn.putheader(name, value)
        conn.endheaders()
        if source is not None:
            remaining = size
            while remaining:
                block = source.read(min(CHUNK, remaining))
                if not block:
                    raise ValueError('上传期间文件被截断')
                conn.send(block)
                remaining -= len(block)
            if source.read(1):
                raise ValueError('上传期间文件增长；请核实远端对象状态')
        response = conn.getresponse()
        result_headers = dict(response.getheaders())
        if response.status not in allowed_status:
            raw = response.read(MAX_RESPONSE + 1)
            code = ''
            if len(raw) <= MAX_RESPONSE and raw:
                try:
                    code = xml_root(raw).findtext('Code', '')
                except (ET.ParseError, ValueError):
                    pass
            raise ValueError('HTTP {} {}；RequestId={}（不自动重试或跳转）'.format(
                response.status, code, response.getheader('x-amz-request-id', '')))
        if output is not None:
            expected = response.getheader('Content-Length')
            expected = int(expected) if expected is not None else None
            total = 0
            with open(output, 'xb') as dest:
                created = True
                while True:
                    block = response.read(CHUNK)
                    if not block:
                        break
                    dest.write(block)
                    total += len(block)
                if expected is not None and total != expected:
                    raise ValueError('下载长度不匹配')
            print('下载完成：{}，{} 字节'.format(output, total))
            return result_headers, b''
        raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise ValueError('响应超过 8 MiB')
        print('HTTP {}'.format(response.status))
        return result_headers, raw
    except BaseException:
        if created:
            os.remove(output)
        raise
    finally:
        conn.close()


def xml_escape(value):
    return html.escape(value, quote=True)


def multipart_upload(filename, key, part_size_mib, overwrite):
    part_size = part_size_mib * 1024 * 1024
    if part_size < 5 * 1024 * 1024:
        raise ValueError('part-size 至少为 5 MiB')
    total_size = os.path.getsize(filename)
    if total_size == 0:
        raise ValueError('S3 分片上传不接受空文件')
    if (total_size + part_size - 1) // part_size > 10000:
        raise ValueError('分片数量超过 10000，请增大 part-size')
    key = key or os.path.basename(filename)
    extra = {'content-type': mimetypes.guess_type(filename)[0] or 'application/octet-stream'}
    upload_id = None
    parts = []
    try:
        _, raw = request('POST', key, params=(('uploads', ''),), extra=extra)
        upload_id = xml_root(raw).findtext('UploadId')
        if not upload_id:
            raise ValueError('初始化分片上传未返回 UploadId')
        with open(filename, 'rb') as source:
            part_number = 1
            while True:
                block = source.read(part_size)
                if not block:
                    break
                print('上传分片 {}/{}（{} 字节）'.format(
                    part_number, (total_size + part_size - 1) // part_size, len(block)))
                response_headers, _ = request(
                    'PUT', key,
                    params=(('partNumber', str(part_number)), ('uploadId', upload_id)),
                    source=io.BytesIO(block), allowed_status=(200,))
                etag = response_headers.get('ETag') or response_headers.get('etag')
                if not etag:
                    raise ValueError('UploadPart 未返回 ETag，分片号 {}'.format(part_number))
                parts.append((part_number, etag))
                part_number += 1
        body = ['<CompleteMultipartUpload xmlns="http://s3.amazonaws.com/doc/2006-03-01/">']
        for number, etag in parts:
            body.append('<Part><PartNumber>{}</PartNumber><ETag>{}</ETag></Part>'.format(
                number, xml_escape(etag)))
        body.append('</CompleteMultipartUpload>')
        complete = ''.join(body).encode('utf-8')
        response_headers, raw = request(
            'POST', key, params=(('uploadId', upload_id),),
            source=io.BytesIO(complete),
            extra={'content-type': 'application/xml'}, allowed_status=(200,))
        root = xml_root(raw)
        if root.tag == 'Error':
            raise ValueError('CompleteMultipartUpload 失败：{}'.format(root.findtext('Code', 'Error')))
        if root.findtext('ETag'):
            print('分片上传完成，ETag={}'.format(root.findtext('ETag')))
        return response_headers
    except BaseException:
        if upload_id:
            try:
                request('DELETE', key, params=(('uploadId', upload_id),), allowed_status=(204,))
            except Exception:
                print('警告：AbortMultipartUpload 失败，UploadId={}'.format(upload_id), file=sys.stderr)
        raise


def xml_request(method, params, root):
    import base64
    body = ET.tostring(root, encoding='utf-8', xml_declaration=True)
    return request(method, params=params, source=io.BytesIO(body), extra={
        'content-type': 'application/xml',
        'content-md5': base64.b64encode(hashlib.md5(body).digest()).decode('ascii')})


def lifecycle_config(filename=None):
    if filename is None:
        _, raw = request('GET', params=(('lifecycle', ''),))
        print(raw.decode('utf-8'))
        return
    with open(filename, 'rb') as source:
        raw = source.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise ValueError('生命周期配置超过 8 MiB')
    root = xml_root(raw)
    if root.tag != 'LifecycleConfiguration' or not root.findall('Rule'):
        raise ValueError('需要包含 Rule 的 LifecycleConfiguration XML 完整配置')
    root.set('xmlns', 'http://s3.amazonaws.com/doc/2006-03-01/')
    xml_request('PUT', (('lifecycle', ''),), root)
    print('桶生命周期配置已替换')


def change_mime(key, mime):
    if not mime.strip() or '/' not in mime or '\r' in mime or '\n' in mime:
        raise ValueError('MIME 格式错误，例如 application/pdf')
    headers, _ = request('HEAD', key)
    headers = {name.lower(): value for name, value in headers.items()}
    if int(headers.get('content-length', '0')) > 5 * 1024 ** 3:
        raise ValueError('超过 5 GiB 的对象需要分片复制，当前不支持修改 MIME')
    if headers.get('x-amz-missing-meta', '0') != '0':
        raise ValueError('无法读取完整元数据，拒绝复制以免丢失属性')
    if any(name.startswith('x-amz-server-side-encryption-customer-') for name in headers):
        raise ValueError('当前不支持修改 SSE-C 对象的 MIME')
    if not headers.get('etag'):
        raise ValueError('缺少 ETag，无法进行条件复制')
    preserved = {'cache-control', 'content-disposition', 'content-encoding',
                 'content-language', 'expires', 'x-amz-storage-class',
                 'x-amz-website-redirect-location', 'x-amz-server-side-encryption',
                 'x-amz-server-side-encryption-aws-kms-key-id',
                 'x-amz-server-side-encryption-bucket-key-enabled'}
    extra = {name: value for name, value in headers.items()
             if name in preserved or name.startswith('x-amz-meta-')}
    copy_source = quote('/' + BUCKET_NAME + '/' + key, safe='/~')
    if headers.get('x-amz-version-id'):
        copy_source += '?versionId=' + quote(headers['x-amz-version-id'], safe='~')
    extra.update({'content-type': mime, 'x-amz-copy-source': copy_source,
                  'x-amz-copy-source-if-match': headers['etag'],
                  'x-amz-metadata-directive': 'REPLACE', 'x-amz-tagging-directive': 'COPY'})
    _, raw = request('PUT', key, extra=extra)
    root = xml_root(raw)
    if root.tag != 'CopyObjectResult':
        raise ValueError('修改 MIME 失败：' + root.findtext('Code', '无效复制响应'))
    print(json.dumps({'key': key, 'Content-Type': mime, 'ETag': root.findtext('ETag')},
                     ensure_ascii=False, indent=2))


def batch_delete(filename):
    with open(filename, encoding='utf-8') as source:
        objects = json.load(source)
    if not isinstance(objects, list) or not 1 <= len(objects) <= 1000:
        raise ValueError('删除文件必须是包含 1 到 1000 项的 JSON 数组')
    root = ET.Element('Delete', xmlns='http://s3.amazonaws.com/doc/2006-03-01/')
    for item in objects:
        if isinstance(item, str):
            item = {'key': item}
        if (not isinstance(item, dict) or set(item) - {'key', 'versionId'}
                or not isinstance(item.get('key'), str) or not item['key']):
            raise ValueError('每项必须是非空 key 字符串或包含 key、可选 versionId 的对象')
        node = ET.SubElement(root, 'Object')
        ET.SubElement(node, 'Key').text = item['key']
        if 'versionId' in item:
            if not isinstance(item['versionId'], str) or not item['versionId']:
                raise ValueError('versionId 必须为非空字符串')
            ET.SubElement(node, 'VersionId').text = item['versionId']
    ET.SubElement(root, 'Quiet').text = 'false'
    _, raw = xml_request('POST', (('delete', ''),), root)
    result = xml_root(raw)
    if result.tag != 'DeleteResult':
        raise ValueError('批量删除失败：' + result.findtext('Code', '无效响应'))
    deleted = [{child.tag: child.text for child in node} for node in result.findall('Deleted')]
    errors = [{child.tag: child.text for child in node} for node in result.findall('Error')]
    print(json.dumps({'deleted': deleted, 'errors': errors}, ensure_ascii=False, indent=2))
    return 1 if errors else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    put = sub.add_parser('put')
    put.add_argument('file')
    put.add_argument('--key')
    put.add_argument('--overwrite', action='store_true')
    multipart = sub.add_parser('multipart')
    multipart.add_argument('file')
    multipart.add_argument('--key')
    multipart.add_argument('--part-size', type=int, default=64, metavar='MIB')
    multipart.add_argument('--overwrite', action='store_true')
    get = sub.add_parser('get')
    get.add_argument('key')
    get.add_argument('output', help='现有目录或完整文件路径，不覆盖文件')
    sub.add_parser('head').add_argument('key')
    listing = sub.add_parser('list')
    listing.add_argument('--prefix', default='')
    listing.add_argument('--token', default='')
    listing.add_argument('--max-keys', type=int, default=1000)
    delete = sub.add_parser('delete')
    delete.add_argument('key')
    delete.add_argument('--yes', action='store_true')
    lifecycle = sub.add_parser('lifecycle', help='查询或替换完整桶生命周期配置')
    lifecycle.add_argument('--file', help='完整 LifecycleConfiguration XML；不传则查询')
    lifecycle.add_argument('--yes', action='store_true', help='确认替换所有已有生命周期规则')
    mime = sub.add_parser('mime', help='通过同 key 复制修改 MIME；ACL 会重置，版本桶产生新版本')
    mime.add_argument('key')
    mime.add_argument('content_type')
    mime.add_argument('--yes', action='store_true')
    batch = sub.add_parser('delete-batch', help='批量删除；JSON 数组，最多 1000 项')
    batch.add_argument('file', help='例如 ["a.txt", {"key":"b.txt", "versionId":"..."}]')
    batch.add_argument('--yes', action='store_true')
    args = parser.parse_args()
    try:
        if args.command in ('lifecycle', 'mime', 'delete-batch'):
            if (args.command != 'lifecycle' or args.file is not None) and not args.yes:
                raise ValueError('修改操作需要 --yes 确认；生命周期会替换全部规则，复制会重置 ACL，删除可能不可恢复')
            if args.command == 'lifecycle':
                lifecycle_config(args.file)
            elif args.command == 'mime':
                if not args.key:
                    raise ValueError('key 不能为空')
                change_mime(args.key, args.content_type)
            else:
                return batch_delete(args.file)
            return 0
        if args.command not in ('list', 'put', 'multipart') and not args.key:
            raise ValueError('key 不能为空')
        if args.command == 'multipart':
            headers = multipart_upload(args.file, args.key, args.part_size, args.overwrite)
        elif args.command == 'put':
            key = args.key if args.key is not None else os.path.basename(args.file)
            if not key:
                raise ValueError('key 不能为空')
            extra = {'content-type': mimetypes.guess_type(args.file)[0] or 'application/octet-stream'}
            if not args.overwrite:
                extra['if-none-match'] = '*'
            with open(args.file, 'rb') as source:
                headers, _ = request('PUT', key, source=source, extra=extra)
        elif args.command == 'get':
            output = args.output
            if os.path.isdir(output):
                name = args.key.rsplit('/', 1)[-1]
                if name in ('', '.', '..') or '\\' in name:
                    raise ValueError('该 key 无安全文件名，请指定完整保存路径')
                output = os.path.join(output, name)
            headers, _ = request('GET', args.key, output=output)
        elif args.command == 'head':
            headers, _ = request('HEAD', args.key)
        elif args.command == 'delete':
            if not args.yes:
                raise ValueError('删除需要 --yes；未版本化桶会永久删除对象')
            headers, _ = request('DELETE', args.key)
        else:
            if not 1 <= args.max_keys <= 1000:
                raise ValueError('max-keys 必须为 1 到 1000')
            params = [('list-type', '2'), ('encoding-type', 'url'),
                      ('prefix', args.prefix), ('max-keys', args.max_keys)]
            if args.token:
                params.append(('continuation-token', args.token))
            headers, raw = request('GET', params=params)
            root = xml_root(raw)
            encoded = root.findtext('EncodingType') == 'url'
            objects = []
            for item in root.findall('Contents'):
                key = item.findtext('Key', '')
                objects.append({'key': unquote(key) if encoded else key,
                                'size': item.findtext('Size'), 'etag': item.findtext('ETag')})
            print(json.dumps({'objects': objects,
                              'isTruncated': root.findtext('IsTruncated'),
                              'nextContinuationToken': root.findtext('NextContinuationToken')},
                             ensure_ascii=False, indent=2))
            return 0
        object_fields = {
            'content-type', 'content-length', 'etag', 'last-modified',
            'content-encoding', 'content-disposition', 'content-language',
            'cache-control', 'expires', 'x-amz-version-id',
            'x-amz-storage-class', 'x-amz-expiration', 'x-amz-restore',
            'x-amz-delete-marker', 'x-amz-missing-meta',
        }
        properties = {name: value for name, value in headers.items()
                      if name.lower() in object_fields
                      or name.lower().startswith('x-amz-meta-')
                      or name.lower().startswith('x-amz-checksum-')}
        print(json.dumps(properties, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, http.client.HTTPException, ET.ParseError) as exc:
        print('错误：{}'.format(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    sys.exit(main())
