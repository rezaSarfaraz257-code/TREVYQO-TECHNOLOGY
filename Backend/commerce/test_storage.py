from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from commerce.storage import PrivateAssetStorage


class PrivateAssetStorageConfigurationTests(SimpleTestCase):
    @override_settings(
        PRIVATE_ASSET_STORAGE_BACKEND="s3",
        PRIVATE_ASSET_STORAGE_BUCKET="trevyqo-private-assets",
        PRIVATE_ASSET_STORAGE_REGION="auto",
        PRIVATE_ASSET_STORAGE_ENDPOINT_URL="https://account-id.r2.cloudflarestorage.com",
        PRIVATE_ASSET_STORAGE_PATH_STYLE=False,
        PRIVATE_ASSET_STORAGE_SERVER_SIDE_ENCRYPTION=False,
    )
    @patch("storages.backends.s3.S3Storage")
    def test_r2_does_not_receive_unsupported_sse_request_header(self, s3_storage):
        PrivateAssetStorage()

        kwargs = s3_storage.call_args.kwargs
        self.assertEqual(kwargs["bucket_name"], "trevyqo-private-assets")
        self.assertEqual(kwargs["endpoint_url"], "https://account-id.r2.cloudflarestorage.com")
        self.assertEqual(kwargs["object_parameters"], {})
        self.assertTrue(kwargs["querystring_auth"])
        self.assertIsNone(kwargs["custom_domain"])

    @override_settings(
        PRIVATE_ASSET_STORAGE_BACKEND="s3",
        PRIVATE_ASSET_STORAGE_BUCKET="trevyqo-private-assets",
        PRIVATE_ASSET_STORAGE_REGION="us-east-1",
        PRIVATE_ASSET_STORAGE_ENDPOINT_URL="",
        PRIVATE_ASSET_STORAGE_PATH_STYLE=False,
        PRIVATE_ASSET_STORAGE_SERVER_SIDE_ENCRYPTION=True,
    )
    @patch("storages.backends.s3.S3Storage")
    def test_aws_s3_keeps_server_side_encryption_header(self, s3_storage):
        PrivateAssetStorage()

        self.assertEqual(
            s3_storage.call_args.kwargs["object_parameters"],
            {"ServerSideEncryption": "AES256"},
        )

    @override_settings(PRIVATE_ASSET_STORAGE_BACKEND="disabled")
    def test_unconfigured_storage_fails_closed_instead_of_using_ephemeral_disk(self):
        storage = PrivateAssetStorage()

        with self.assertRaisesRegex(OSError, "storage is not configured"):
            storage.exists("listing-assets/test/file.zip")

        with self.assertRaisesRegex(OSError, "storage is not configured"):
            storage.save("listing-assets/test/file.zip", None)
