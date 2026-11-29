import base64
from unittest.mock import patch

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from django.test import SimpleTestCase, override_settings

from commerce.providers.hesabpay import (
    HesabPayProtocolError,
    HesabPayRejected,
    encrypt_receiver_pin,
    refund_transaction,
)


class HesabPayRefundProviderTests(SimpleTestCase):
    @override_settings(HESABPAY_API_KEY="sandbox-api-key-for-tests")
    def test_pin_encryption_uses_random_iv_and_documented_aes_format(self):
        first = base64.b64decode(encrypt_receiver_pin("123456"), validate=True)
        second = base64.b64decode(encrypt_receiver_pin("123456"), validate=True)
        self.assertEqual(len(first[:16]), 16)
        self.assertNotEqual(first[:16], second[:16])
        key = b"sandbox-api-key-for-tests"[:32].ljust(32, bytes(1))
        decryptor = Cipher(algorithms.AES(key), modes.CBC(first[:16])).decryptor()
        padded = decryptor.update(first[16:]) + decryptor.finalize()
        unpadder = padding.PKCS7(algorithms.AES.block_size).unpadder()
        self.assertEqual(unpadder.update(padded) + unpadder.finalize(), b"123456")

    @override_settings(HESABPAY_API_KEY="sandbox-api-key-for-tests")
    @patch("commerce.providers.hesabpay._request")
    def test_refund_uses_original_transaction_id_and_encrypted_pin(self, request):
        request.return_value = {
            "success": True, "status_code": 10,
            "transaction_id": "sandbox-refund-123", "message": "Refund successful",
        }
        result = refund_transaction("original-payment-123", "123456")
        self.assertEqual(result["transaction_id"], "sandbox-refund-123")
        args = request.call_args.args
        self.assertEqual(args[0], "POST")
        self.assertEqual(args[1], "/api/v1/hesab/refund/transaction")
        payload = args[2]
        self.assertEqual(payload["hesab_transaction_id"], "original-payment-123")
        self.assertNotEqual(payload["pin"], "123456")
        self.assertEqual(payload.keys(), {"hesab_transaction_id", "pin"})

    @override_settings(HESABPAY_API_KEY="sandbox-api-key-for-tests")
    @patch("commerce.providers.hesabpay._request")
    def test_http_200_without_confirmed_success_is_not_success(self, request):
        request.return_value = {"success": True, "transaction_id": "missing-status"}
        with self.assertRaises(HesabPayProtocolError):
            refund_transaction("original-payment-123", "123456")

    @override_settings(HESABPAY_API_KEY="sandbox-api-key-for-tests")
    @patch("commerce.providers.hesabpay._request")
    def test_provider_explicit_rejection_is_not_success(self, request):
        request.return_value = {"success": False, "message": "rejected"}
        with self.assertRaises(HesabPayRejected):
            refund_transaction("original-payment-123", "123456")
