import hashlib
import hmac
import unittest

from whatsapp_security import is_valid_meta_signature


class MetaSignatureTests(unittest.TestCase):
    def setUp(self):
        self.app_secret = "test-app-secret"
        self.body = b'{"object":"whatsapp_business_account"}'
        digest = hmac.new(self.app_secret.encode(), self.body, hashlib.sha256).hexdigest()
        self.signature = f"sha256={digest}"

    def test_accepts_valid_signature(self):
        self.assertTrue(is_valid_meta_signature(self.body, self.signature, self.app_secret))

    def test_rejects_modified_body(self):
        self.assertFalse(is_valid_meta_signature(self.body + b" ", self.signature, self.app_secret))

    def test_rejects_missing_or_malformed_credentials(self):
        self.assertFalse(is_valid_meta_signature(self.body, None, self.app_secret))
        self.assertFalse(is_valid_meta_signature(self.body, "invalid", self.app_secret))
        self.assertFalse(is_valid_meta_signature(self.body, "sha256=é", self.app_secret))
        self.assertFalse(is_valid_meta_signature(self.body, self.signature, ""))


if __name__ == "__main__":
    unittest.main()
