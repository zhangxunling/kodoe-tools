import os
import tempfile
import unittest
from unittest.mock import patch

import qiniu_kodo_callback_batch as batch


class CallbackBatchTests(unittest.TestCase):
    def make_csv(self, text):
        handle = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", delete=False)
        handle.write(text)
        handle.close()
        self.addCleanup(lambda: os.unlink(handle.name))
        return handle.name

    def test_dry_run_does_not_request(self):
        filename = self.make_csv("bucket,name,callback_url\nb1,rule_1,https://example.com/callback\n")
        with patch.object(batch, "request") as call:
            self.assertEqual(batch.main([filename]), 0)
            call.assert_not_called()

    def test_new_api_operation(self):
        row = {"bucket": "bucket/a", "name": "rule_1", "callback_url": "https://example.com/callback"}
        self.assertEqual(
            batch.operation(row, "new"),
            (
                "PUT",
                "/buckets/bucket%2Fa/events/rule_1",
                {},
                {
                    "name": "rule_1",
                    "events": ["put"],
                    "callbackURLs": ["https://example.com/callback"],
                },
            ),
        )

    def test_old_api_operation(self):
        row = {"bucket": "b1", "name": "rule_1", "callback_url": "https://example.com/callback"}
        self.assertEqual(
            batch.operation(row, "old"),
            (
                "POST",
                "/events/update",
                {
                    "bucket": "b1",
                    "name": "rule_1",
                    "event": ["put"],
                    "callbackURL": "https://example.com/callback",
                },
                None,
            ),
        )

    def test_execute_requires_confirmation(self):
        filename = self.make_csv("bucket,name,callback_url\nb1,rule_1,https://example.com/callback\n")
        self.assertEqual(batch.main([filename, "--execute"]), 2)


if __name__ == "__main__":
    unittest.main()
