import csv
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import qiniu_kodo_aksk_batch as batch


class BatchTests(unittest.TestCase):
    def make_csv(self, text):
        handle = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", delete=False)
        handle.write(text)
        handle.close()
        self.addCleanup(lambda: os.unlink(handle.name))
        return handle.name

    def test_dry_run_create_does_not_request(self):
        filename = self.make_csv("app,key,uid\na, ,u1\n")
        with patch.object(batch, "request") as call:
            self.assertEqual(batch.main(["create", filename]), 0)
            call.assert_not_called()

    def test_disable_requires_key_and_confirmation(self):
        filename = self.make_csv("app,key\na,\n")
        self.assertEqual(batch.main(["disable", filename]), 2)

    def test_admin_operation_shape(self):
        row = {"app": "a", "key": "AK/1", "uid": "u1"}
        self.assertEqual(
            batch.operation(row, type("Args", (), {"action": "disable", "api": "admin", "state": "disabled"})()),
            ("PUT", "/admin/accessKeys/AK%2F1", {}, {"state": "disabled", "uid": "u1"}),
        )


if __name__ == "__main__":
    unittest.main()
