import base64
import contextlib
import hashlib
import io
import json
import tempfile
import time
import unittest
import zlib
from pathlib import Path

from qiniu_upload import (MIB, Uploader, UploadError, encode, make_upload_token,
                          policy_from_token, validate_host)


class FakeUploader(Uploader):
    def __init__(self, fail_part=False):
        super().__init__(None, 'https://example.invalid', 'test')
        self.calls = []
        self.fail_part = fail_part

    def request(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        if path.startswith('/mkblk/'):
            data = kwargs['data']
            return {'ctx': str(len(self.calls)), 'offset': len(data),
                    'crc32': zlib.crc32(data) & 0xffffffff}
        if method == 'POST' and path.endswith('/uploads'):
            return {'uploadId': 'sample'}
        if method == 'PUT':
            if self.fail_part:
                raise UploadError('test failure')
            return {'etag': 'sample-etag', 'md5': hashlib.md5(kwargs['data']).hexdigest()}
        return {'key': 'sample'}


class UploadTests(unittest.TestCase):
    def test_policy(self):
        generated = policy_from_token(make_upload_token('ak', 'sk', 'bucket', 'dir/key'))
        self.assertEqual(generated['scope'], 'bucket:dir/key')
        self.assertEqual(generated['saveKey'], 'dir/key')
        data = {'scope': 'bucket:key', 'deadline': int(time.time()) + 1000}
        token = 'ak:signature:' + encode(json.dumps(data))
        self.assertEqual(policy_from_token(token), data)
        data['deadline'] = 1
        with self.assertRaises(UploadError):
            policy_from_token('ak:signature:' + encode(json.dumps(data)))
        with self.assertRaises(UploadError):
            policy_from_token('invalid')

    def test_host(self):
        self.assertEqual(validate_host('https://example.invalid/'), 'https://example.invalid')
        for host in ['http://example.invalid', 'https://x/y', 'https://user:pass@x']:
            with self.assertRaises(UploadError):
                validate_host(host)

    def test_encoding(self):
        self.assertEqual(base64.urlsafe_b64decode(encode('目录/a:b')).decode(), '目录/a:b')

    def test_v1_and_v2(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'sample.bin'
            path.write_bytes(b'x' * (4 * MIB + 3))
            client = FakeUploader()
            client.v1(path, 'dir/key', None)
            self.assertEqual([call[1] for call in client.calls[:2]],
                             ['/mkblk/4194304', '/mkblk/3'])
            self.assertEqual(client.calls[-1][2]['data'], b'1,2')
            client = FakeUploader()
            client.v2(path, 'bucket', 'dir/key', None, 4 * MIB)
            parts = client.calls[-1][2]['json']['parts']
            self.assertEqual([part['partNumber'] for part in parts], [1, 2])
            client = FakeUploader(fail_part=True)
            with self.assertRaises(UploadError):
                client.v2(path, 'bucket', None, None, 4 * MIB)
            self.assertEqual(client.calls[-1][0], 'DELETE')

    def test_v2_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'empty'
            path.touch()
            client = FakeUploader()
            with self.assertRaises(UploadError):
                client.v2(path, 'bucket', None, None, 4 * MIB)
            self.assertEqual(client.calls, [])


class HttpTests(unittest.TestCase):
    def setUp(self):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        self.calls = []
        calls = self.calls

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = self.rfile.read(int(self.headers.get('Content-Length', '0')))
                calls.append((self.command, self.path, self.headers, data))
                status = 200
                result = {'key': 'test'}
                if self.path == '/redirect':
                    status = 302
                elif self.path == '/error':
                    status = 401
                elif self.path.startswith('/mkblk/'):
                    result = {'ctx': str(len(calls)), 'offset': len(data),
                              'crc32': zlib.crc32(data) & 0xffffffff}
                elif self.path.endswith('/uploads'):
                    result = {'uploadId': 'upload-test'}
                elif self.command == 'PUT':
                    result = {'etag': 'part-etag', 'md5': hashlib.md5(data).hexdigest()}
                raw = json.dumps(result).encode()
                if self.command == 'DELETE':
                    raw = b''
                elif self.path == '/invalid':
                    raw = b'not json'
                self.send_response(status)
                self.send_header('Content-Length', str(len(raw)))
                self.send_header('X-Reqid', 'local-test')
                self.end_headers()
                self.wfile.write(raw)

            do_PUT = do_POST
            do_DELETE = do_POST

        self.server = HTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.daemon = True
        self.thread.start()
        self.client = Uploader(None, 'http://127.0.0.1:' + str(self.server.server_port), 'test-token')

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def test_direct_stream(self):
        from email.parser import BytesParser
        from email.policy import default
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / '中文 file.bin'
            for data in (b'', b'\x00\xff' * (MIB + 1)):
                path.write_bytes(data)
                self.client.direct(path, path.name, None)
                _, route, headers, raw = self.calls[-1]
                self.assertEqual(route, '/')
                self.assertEqual(int(headers['Content-Length']), len(raw))
                self.assertIsNone(headers.get('Transfer-Encoding'))
                self.assertIsNone(headers.get('Authorization'))
                message = BytesParser(policy=default).parsebytes(
                    ('Content-Type: ' + headers['Content-Type'] + '\r\n\r\n').encode() + raw)
                fields = {part.get_param('name', header='Content-Disposition'):
                          part.get_payload(decode=True) for part in message.iter_parts()}
                self.assertEqual(fields['file'], data)
                self.assertEqual(fields['token'], b'test-token')
                self.assertEqual(fields['key'].decode(), path.name)

    def test_prints_direct_token_and_fragment_authorization(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'test.bin'
            path.write_bytes(b'x' * (4 * MIB + 1))
            output = io.StringIO()
            with contextlib.redirect_stderr(output):
                self.client.direct(path, path.name, None)
                self.client.v2(path, 'bucket', path.name, None, 4 * MIB)
            text = output.getvalue()
            self.assertIn('multipart token: test-token', text)
            self.assertEqual(text.count('Authorization: UpToken test-token'), 4)

    def test_real_http_v1_v2(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'test.bin'
            path.write_bytes(b'x' * (4 * MIB + 1))
            self.client.v1(path, path.name, None)
            self.assertEqual(self.calls[-1][3], b'1,2')
            self.calls.clear()
            self.client.v2(path, 'bucket', path.name, None, 4 * MIB)
            body = json.loads(self.calls[-1][3])
            self.assertEqual([p['partNumber'] for p in body['parts']], [1, 2])
            for _, _, headers, _ in self.calls:
                self.assertEqual(headers['Authorization'], 'UpToken test-token')
            self.assertEqual(self.client.request('DELETE', '/cleanup'), {})

    def test_errors_and_no_redirect(self):
        for route in ('/redirect', '/error', '/invalid'):
            with self.assertRaises(UploadError):
                self.client.request('POST', route)
        self.assertEqual(len(self.calls), 3)


if __name__ == '__main__':
    unittest.main()
