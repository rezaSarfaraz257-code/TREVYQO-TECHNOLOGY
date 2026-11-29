"""Production settings must fail closed instead of silently using SQLite."""
import os
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase

BACKEND_DIR = Path(__file__).resolve().parents[1]


class ProductionDatabaseConfigurationTests(SimpleTestCase):
    def run_settings_import(self, database_url=None, storage_backend="s3"):
        env = os.environ.copy()
        env.update({
            "DJANGO_DEBUG": "false",
            "DJANGO_SECRET_KEY": "ci-production-settings-test-secret-not-for-deployment-000000000000",
            "DJANGO_ALLOWED_HOSTS": "marketplace.example.test",
            "SECURE_SSL_REDIRECT": "true",
            "SECURE_HSTS_SECONDS": "31536000",
            "PRIVATE_ASSET_STORAGE_BACKEND": storage_backend,
            "PRIVATE_ASSET_STORAGE_BUCKET": "ci-private-bucket",
            "PRIVATE_ASSET_STORAGE_REGION": "us-east-1",
        })
        if database_url is None:
            env.pop("DATABASE_URL", None)
        else:
            env["DATABASE_URL"] = database_url
        return subprocess.run(
            [sys.executable, "-c", "import config.settings; print(f'PRIVATE_ASSET_STORAGE_ENABLED = {config.settings.PRIVATE_ASSET_STORAGE_ENABLED}')"], cwd=BACKEND_DIR, env=env,
            capture_output=True, text=True, timeout=15, check=False,
        )

    def test_production_rejects_missing_database_url(self):
        result = self.run_settings_import()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Production DATABASE_URL is required", result.stderr)

    def test_production_rejects_sqlite_database_url(self):
        result = self.run_settings_import("sqlite:////tmp/trevyqo-production-must-not-use-sqlite.sqlite3")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must use PostgreSQL", result.stderr)

    def test_production_accepts_postgresql_configuration_without_connecting(self):
        result = self.run_settings_import("postgresql://trevyqo:ci-only@127.0.0.1:5432/trevyqo")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_production_starts_with_private_asset_storage_disabled(self):
        result = self.run_settings_import(
            "postgresql://trevyqo:ci-only@127.0.0.1:5432/trevyqo",
            storage_backend="disabled",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PRIVATE_ASSET_STORAGE_ENABLED = False", result.stdout + result.stderr)

    def test_production_rejects_ephemeral_filesystem_asset_storage(self):
        result = self.run_settings_import(
            "postgresql://trevyqo:ci-only@127.0.0.1:5432/trevyqo",
            storage_backend="filesystem",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot use ephemeral filesystem storage", result.stderr)

    def test_debug_development_keeps_local_sqlite_fallback(self):
        env = os.environ.copy()
        env.update({"DJANGO_DEBUG": "true"})
        env.pop("DATABASE_URL", None)
        result = subprocess.run(
            [sys.executable, "-c", "import config.settings; assert config.settings.DATABASES['default']['ENGINE'] == 'django.db.backends.sqlite3'"],
            cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=15, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
