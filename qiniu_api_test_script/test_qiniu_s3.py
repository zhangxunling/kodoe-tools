"""Offline tests; no real credentials or storage requests."""
import hashlib
import http.server
import io
import os
import tempfile
import threading
import unittest

import qiniu_s3 as s3
from unittest.mock import patch


class ManagementTests(unittest.TestCase):
    def test_mime_preserves_metadata(self):
        replies = [({'Content-Length': '10', 'ETag': '"old"',
                     'X-Amz-Meta-Source': 'test', 'Cache-Control': 'max-age=60',
                     'Server': 'internal'}, b''),
                   ({}, b'<CopyObjectResult><ETag>new</ETag></CopyObjectResult>')]
        with patch.object(s3, 'request', side_effect=replies) as call:
            s3.change_mime('a b', 'text/plain')
            extra = call.call_args[1]['extra']
            self.assertEqual(extra['x-amz-meta-source'], 'test')
            self.assertEqual(extra['content-type'], 'text/plain')
            self.assertEqual(extra['x-amz-copy-source-if-match'], '"old"')
            self.assertNotIn('server', extra)

    def test_copy_embedded_error(self):
        with patch.object(s3, 'request', side_effect=[
                ({'ETag': 'old'}, b''), ({}, b'<Error><Code>Denied</Code></Error>')]):
            with self.assertRaises(ValueError):
                s3.change_mime('a', 'text/plain')

    def test_management_xml(self):
        import base64
        with tempfile.TemporaryDirectory() as directory:
            config = os.path.join(directory, 'lifecycle.xml')
            with open(config, 'w') as target:
                target.write('<LifecycleConfiguration><Rule><ID>logs</ID><Filter><Prefix>logs/</Prefix></Filter><Status>Enabled</Status><Expiration><Days>30</Days></Expiration></Rule></LifecycleConfiguration>')
            def check(method, **kwargs):
                body = kwargs['source'].read()
                self.assertEqual(kwargs['extra']['content-md5'],
                                 base64.b64encode(hashlib.md5(body).digest()).decode('ascii'))
                root = s3.xml_root(body)
                if method == 'PUT':
                    self.assertEqual(root.tag, 'LifecycleConfiguration')
                    self.assertEqual(kwargs['params'], (('lifecycle', ''),))
                    return {}, b''
                self.assertEqual(root.findtext('Object/Key'), 'a&b')
                self.assertEqual(kwargs['params'], (('delete', ''),))
                return {}, b'<DeleteResult><Error><Key>a&amp;b</Key><Code>AccessDenied</Code></Error></DeleteResult>'
            with patch.object(s3, 'request', side_effect=check):
                s3.lifecycle_config(config)
                batch = os.path.join(directory, 'delete.json')
                with open(batch, 'w') as target:
                    target.write('["a&b"]')
                self.assertEqual(s3.batch_delete(batch), 1)

    def test_mutations_require_confirmation(self):
        for args in (['mime', 'a', 'text/plain'], ['delete-batch', 'keys.json'],
                     ['lifecycle', '--file', 'rules.xml']):
            with patch('sys.argv', ['qiniu_s3.py'] + args), patch.object(s3, 'request') as call:
                self.assertEqual(s3.main(), 1)
                call.assert_not_called()


class Handler(http.server.BaseHTTPRequestHandler):
    payload = b''
    seen = []

    def log_message(self, *args):
        pass

    def do_PUT(self):
        data = self.rfile.read(int(self.headers['Content-Length']))
        type(self).payload = data
        type(self).seen.append((self.path, self.headers))
        if hashlib.sha256(data).hexdigest() != self.headers['x-amz-content-sha256']:
            self.send_error(400)
            return
        self.send_response(200)
        self.send_header('Content-Length', '0')
        self.end_headers()

    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-Length', str(len(self.payload)))
        self.end_headers()
        self.wfile.write(self.payload)

    def do_HEAD(self):
        self.send_response(200)
        self.send_header('Content-Length', str(len(self.payload)))
        self.end_headers()

    def do_DELETE(self):
        self.send_response(204)
        self.end_headers()


class Tests(unittest.TestCase):
    def setUp(self):
        s3.AK, s3.SK, s3.BUCKET_NAME = 'example', 'secret', 'bucket'
        s3.REGION, s3.SESSION_TOKEN = 'us-east-1', ''
        s3.ADDRESSING_STYLE = 'path'
        s3.ENDPOINT = 'https://example.com'

    def test_encoding(self):
        _, _, path, query = s3.address('中 文/a//../b+%', [('prefix', 'a b/'), ('list-type', '2')])
        self.assertEqual(path, '/bucket/%E4%B8%AD%20%E6%96%87/a//../b%2B%25')
        self.assertEqual(query, 'list-type=2&prefix=a%20b%2F')
        s3.ADDRESSING_STYLE = 'virtual'
        self.assertEqual(s3.address('a', ())[1:3], ('bucket.example.com', '/a'))

    def test_signature_vector(self):
        s3.AK = 'AKIAIOSFODNN7EXAMPLE'
        s3.SK = 'wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY'
        headers = s3.signature('GET', '/test.txt', '',
                               {'host': 'examplebucket.s3.amazonaws.com', 'range': 'bytes=0-9'},
                               hashlib.sha256(b'').hexdigest(), '20130524T000000Z')
        self.assertTrue(headers['authorization'].endswith(
            'f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41'))

    def test_multipart_flow(self):
        original = s3.request
        calls = []

        def fake_request(method, key='', params=(), source=None, output=None, extra=None,
                         allowed_status=(200, 204)):
            calls.append((method, key, tuple(params)))
            if method == 'POST' and ('uploads', '') in params:
                return {}, b'<InitiateMultipartUploadResult><UploadId>upload-1</UploadId></InitiateMultipartUploadResult>'
            if method == 'PUT':
                return {'ETag': '"etag-{}"'.format(dict(params)['partNumber'])}, b''
            if method == 'POST':
                return {}, b'<CompleteMultipartUploadResult><ETag>"final"</ETag></CompleteMultipartUploadResult>'
            raise AssertionError(method)

        s3.request = fake_request
        try:
            with tempfile.NamedTemporaryFile() as source:
                source.write(b'x' * (5 * 1024 * 1024 + 1))
                source.flush()
                s3.multipart_upload(source.name, 'large.bin', 5, True)
            self.assertEqual([item[0] for item in calls], ['POST', 'PUT', 'PUT', 'POST'])
            self.assertEqual(calls[1][2][0], ('partNumber', '1'))
        finally:
            s3.request = original

    def test_local_http(self):
        server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        s3.ENDPOINT = 'http://127.0.0.1:' + str(server.server_port)
        try:
            data = b'test-content' * 1000
            s3.request('PUT', 'a b', source=io.BytesIO(data), extra={'if-none-match': '*'})
            self.assertEqual(Handler.seen[-1][0], '/bucket/a%20b')
            self.assertEqual(Handler.seen[-1][1]['If-None-Match'], '*')
            with tempfile.TemporaryDirectory() as directory:
                target = os.path.join(directory, 'out')
                s3.request('GET', 'a b', output=target)
                with open(target, 'rb') as source:
                    self.assertEqual(source.read(), data)
                with self.assertRaises(FileExistsError):
                    s3.request('GET', 'a b', output=target)
                self.assertTrue(os.path.isfile(target))
            headers, raw = s3.request('HEAD', 'a b')
            self.assertEqual(raw, b'')
            self.assertEqual(headers['Content-Length'], str(len(data)))
            s3.request('DELETE', 'a b')
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    unittest.main()
