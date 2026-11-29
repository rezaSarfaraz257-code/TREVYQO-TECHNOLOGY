#!/usr/bin/env python3
"""Fail-closed tests for QA PostgreSQL wrappers. No live database is contacted."""
import os
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
RESTORE = ROOT / "scripts/qa/restore_postgres_isolated.sh"
BACKUP = ROOT / "scripts/qa/backup_postgres_encrypted.sh"


class OperationsScriptSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "commands.log"
        for name in ("age", "pg_restore", "createdb", "psql", "sha256sum"):
            tool = self.bin / name
            tool.write_text(
                "#!/usr/bin/env bash\n"
                "printf '%s\\n' '" + name + " $*' >> \"$COMMAND_LOG\"\n"
                "exit 0\n",
                encoding="utf-8",
            )
            tool.chmod(0o700)
        (self.bin / "psql").write_text(
            "#!/usr/bin/env bash\\nprintf '%s\\\\n' 'psql $*' >> \\"$COMMAND_LOG\\"\\n"
            "if [[ \\"$*\\" == *--tuples-only* ]]; then printf '%s' \\"$FAKE_DATABASE_EXISTS\\"; fi\\n",
            encoding="utf-8",
        )
        (self.bin / "sha256sum").write_text(
            "#!/usr/bin/env bash\\nprintf '%s\\\\n' 'sha256sum $*' >> \\"$COMMAND_LOG\\"\\n"
            "if [[ \\"$1\\" == --check ]]; then exit \\"$FAKE_CHECKSUM_STATUS\\"; fi\\n",
            encoding="utf-8",
        )
        (self.bin / "psql").chmod(0o700)
        (self.bin / "sha256sum").chmod(0o700)
        self.backup = self.root / "fixture.dump.age"
        self.backup.write_bytes(b"encrypted fixture")
        self.backup.with_name(self.backup.name + ".sha256").write_text("fixture\n")
        self.identity = self.root / "age.identity"
        self.identity.write_text("fixture identity")
        self.passfile = self.root / "pgpass"
        self.passfile.write_text("fixture")
        self.identity.chmod(0o600)
        self.passfile.chmod(0o600)

    def tearDown(self):
        self.tmp.cleanup()

    def env(self, **overrides):
        result = os.environ.copy()
        result.update({
            "PATH": str(self.bin) + os.pathsep + result.get("PATH", ""),
            "COMMAND_LOG": str(self.log),
            "BACKUP_FILE": str(self.backup),
            "AGE_IDENTITY": str(self.identity),
            "PGHOST": "qa-db.internal",
            "RESTORE_ALLOWED_HOST": "qa-db.internal",
            "RESTORE_ENVIRONMENT": "non-production",
            "PGPORT": "5432",
            "PGUSER": "qa_restore",
            "PGPASSFILE": str(self.passfile),
            "PGDATABASE": "trevyqo_restore_ci",
        })
        result.update(overrides)
        return result

    def run_restore(self, **overrides):
        return subprocess.run(
            ["bash", str(RESTORE)], env=self.env(**overrides),
            capture_output=True, text=True, timeout=10, check=False,
        )

    def log_text(self):
        return self.log.read_text() if self.log.exists() else ""

    def assert_no_database_mutation(self):
        self.assertNotIn("createdb ", self.log_text())
        self.assertNotIn("pg_restore ", self.log_text())

    def test_production_environment_is_rejected(self):
        result = self.run_restore(RESTORE_ENVIRONMENT="production")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("RESTORE_ENVIRONMENT", result.stderr)
        self.assert_no_database_mutation()

    def test_non_allowlisted_host_is_rejected(self):
        result = self.run_restore(PGHOST="production-db.internal")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("does not exactly match", result.stderr)
        self.assert_no_database_mutation()

    def test_production_database_name_is_rejected(self):
        result = self.run_restore(PGDATABASE="trevyqo")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("database name must start", result.stderr)
        self.assert_no_database_mutation()

    def test_missing_restore_environment_fails_closed(self):
        env = self.env()
        env.pop("RESTORE_ENVIRONMENT")
        result = subprocess.run(
            ["bash", str(RESTORE)], env=env,
            capture_output=True, text=True, timeout=10, check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("RESTORE_ENVIRONMENT", result.stderr)
        self.assert_no_database_mutation()

    def test_insecure_age_identity_permissions_are_rejected(self):
        self.identity.chmod(0o644)
        result = self.run_restore()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("AGE_IDENTITY must have mode 0600", result.stderr)
        self.assert_no_database_mutation()

    def test_existing_restore_database_is_never_overwritten(self):
        result = self.run_restore(FAKE_DATABASE_EXISTS="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("already exists", result.stderr)
        self.assertNotIn("createdb ", self.log_text())

    def test_checksum_failure_stops_before_database_access(self):
        result = self.run_restore(FAKE_CHECKSUM_STATUS="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("checksum validation failed", result.stderr)
        self.assertNotIn("psql ", self.log_text())
        self.assertNotIn("createdb ", self.log_text())

    def test_insecure_password_file_is_rejected(self):
        self.passfile.chmod(0o644)
        result = self.run_restore()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PGPASSFILE must have mode 0600", result.stderr)
        self.assertNotIn("psql ", self.log_text())

    def test_backup_fails_closed_without_database_configuration(self):
        result = subprocess.run(
            ["bash", str(BACKUP)],
            env={"PATH": self.env()["PATH"]},
            capture_output=True, text=True, timeout=10, check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PGHOST", result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
