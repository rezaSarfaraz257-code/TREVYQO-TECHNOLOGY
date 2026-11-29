#!/usr/bin/env python3
"""Fail-closed tests for QA PostgreSQL wrappers. All database and age tools are isolated stubs."""
import hashlib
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
        self.write_tool("pg_dump", """#!/usr/bin/env python3
import os, sys
with open(os.environ["COMMAND_LOG"], "a", encoding="utf-8") as f:
    f.write("pg_dump " + " ".join(sys.argv[1:]) + "\\n")
sys.stdout.buffer.write(b"postgres-custom-archive-fixture")
""")
        self.write_tool("age", """#!/usr/bin/env python3
import os, pathlib, sys
args = sys.argv[1:]
if os.environ.get("AGE_FAIL") == "1":
    raise SystemExit(9)
if "--encrypt" in args:
    output = pathlib.Path(args[args.index("--output") + 1])
    output.write_bytes(sys.stdin.buffer.read())
elif "--decrypt" in args:
    source = pathlib.Path(args[-1])
    sys.stdout.buffer.write(source.read_bytes())
""")
        self.write_tool("pg_restore", """#!/usr/bin/env python3
import os, sys
data = sys.stdin.buffer.read()
with open(os.environ["COMMAND_LOG"], "a", encoding="utf-8") as f:
    f.write("pg_restore " + " ".join(sys.argv[1:]) + " bytes=" + str(len(data)) + "\\n")
if os.environ.get("PG_RESTORE_FAIL") == "1":
    raise SystemExit(8)
""")
        self.write_tool("psql", """#!/usr/bin/env python3
import os, sys
with open(os.environ["COMMAND_LOG"], "a", encoding="utf-8") as f:
    f.write("psql " + " ".join(sys.argv[1:]) + "\\n")
if os.environ.get("PSQL_EXISTS") == "1":
    print("1")
""")
        self.write_tool("createdb", """#!/usr/bin/env python3
import os, sys
with open(os.environ["COMMAND_LOG"], "a", encoding="utf-8") as f:
    f.write("createdb " + " ".join(sys.argv[1:]) + "\\n")
""")
        self.passfile = self.root / "pgpass"
        self.passfile.write_text("fixture", encoding="utf-8")
        self.passfile.chmod(0o600)
        self.identity = self.root / "age.identity"
        self.identity.write_text("fixture identity", encoding="utf-8")
        self.identity.chmod(0o600)
        self.backup = self.root / "fixture.dump.age"
        self.backup.write_bytes(b"postgres-custom-archive-fixture")
        self.write_checksum(self.backup)
        self.backup_dir = self.root / "backup-output"
        self.backup_dir.mkdir(mode=0o700)

    def write_tool(self, name, source):
        path = self.bin / name
        path.write_text(source, encoding="utf-8")
        path.chmod(0o700)

    def tearDown(self):
        self.tmp.cleanup()

    def env(self, **overrides):
        env = os.environ.copy()
        env.update({
            "PATH": str(self.bin) + os.pathsep + env.get("PATH", ""),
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
        env.update(overrides)
        return env

    def write_checksum(self, archive):
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        archive.with_name(archive.name + ".sha256").write_text(
            f"{digest}  {archive.name}\\n", encoding="utf-8"
        )

    def run_restore(self, **overrides):
        return subprocess.run(
            ["bash", str(RESTORE)], env=self.env(**overrides),
            capture_output=True, text=True, timeout=15, check=False,
        )

    def run_backup(self, **overrides):
        env = self.env(
            PGHOST="qa-db.internal", PGUSER="qa_backup", PGDATABASE="trevyqo",
            PGPASSFILE=str(self.passfile), AGE_RECIPIENT="age1testrecipient",
            BACKUP_DIR=str(self.backup_dir),
        )
        env.update(overrides)
        return subprocess.run(
            ["bash", str(BACKUP)], env=env,
            capture_output=True, text=True, timeout=15, check=False,
        )

    def log_text(self):
        return self.log.read_text(encoding="utf-8") if self.log.exists() else ""

    def test_production_environment_is_rejected_before_database_access(self):
        result = self.run_restore(RESTORE_ENVIRONMENT="production")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("RESTORE_ENVIRONMENT", result.stderr)
        self.assertNotIn("psql ", self.log_text())
        self.assertNotIn("createdb ", self.log_text())

    def test_non_allowlisted_host_is_rejected(self):
        result = self.run_restore(PGHOST="production-db.internal")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("does not exactly match", result.stderr)
        self.assertNotIn("psql ", self.log_text())

    def test_invalid_or_overlong_database_name_is_rejected(self):
        for name in ("trevyqo", "trevyqo_restore_" + "x" * 64, "trevyqo_restore_bad-name"):
            with self.subTest(name=name):
                result = self.run_restore(PGDATABASE=name)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("database name must be", result.stderr)
        self.assertNotIn("psql ", self.log_text())

    def test_missing_restore_environment_fails_closed(self):
        env = self.env()
        env.pop("RESTORE_ENVIRONMENT")
        result = subprocess.run(
            ["bash", str(RESTORE)], env=env, capture_output=True, text=True, timeout=15, check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("RESTORE_ENVIRONMENT", result.stderr)
        self.assertNotIn("psql ", self.log_text())

    def test_insecure_or_symlinked_age_identity_is_rejected(self):
        self.identity.chmod(0o644)
        result = self.run_restore()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("AGE_IDENTITY must have mode 0600", result.stderr)
        self.identity.chmod(0o600)
        linked = self.root / "linked-identity"
        linked.symlink_to(self.identity)
        result = self.run_restore(AGE_IDENTITY=str(linked))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("regular, non-symlink", result.stderr)
        self.assertNotIn("psql ", self.log_text())

    def test_existing_restore_database_is_never_overwritten(self):
        result = self.run_restore(PSQL_EXISTS="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("already exists", result.stderr)
        self.assertNotIn("createdb ", self.log_text())
        self.assertNotIn("pg_restore --no-password", self.log_text())

    def test_restore_streams_decrypted_archive_without_plaintext_temp_files(self):
        temp_dir = self.root / "restore-tmp"
        temp_dir.mkdir(mode=0o700)
        result = self.run_restore(TMPDIR=str(temp_dir))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("createdb ", self.log_text())
        self.assertIn("--single-transaction", self.log_text())
        self.assertEqual(list(temp_dir.iterdir()), [])

    def test_bad_backup_checksum_prevents_restore(self):
        self.backup.with_name(self.backup.name + ".sha256").write_text("bad  fixture.dump.age\\n")
        result = self.run_restore()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("checksum validation failed", result.stderr)
        self.assertNotIn("psql ", self.log_text())

    def test_backup_streams_encrypted_output_and_publishes_valid_checksum(self):
        result = self.run_backup()
        self.assertEqual(result.returncode, 0, result.stderr)
        archive_path = pathlib.Path(result.stdout.split("Encrypted backup created: ", 1)[1].splitlines()[0])
        checksum_path = pathlib.Path(result.stdout.split("Checksum created: ", 1)[1].splitlines()[0])
        self.assertTrue(archive_path.is_file())
        self.assertTrue(checksum_path.is_file())
        self.assertEqual(archive_path.read_bytes(), b"postgres-custom-archive-fixture")
        self.assertIn(archive_path.name, checksum_path.read_text(encoding="utf-8"))
        checked = subprocess.run(
            ["sha256sum", "--check", "--status", str(checksum_path)],
            cwd=archive_path.parent, capture_output=True, check=False,
        )
        self.assertEqual(checked.returncode, 0)
        self.assertEqual(archive_path.parent.stat().st_mode & 0o777, 0o700)

    def test_backup_rejects_insecure_directory_permissions(self):
        insecure = self.root / "insecure-backups"
        insecure.mkdir(mode=0o755)
        insecure.chmod(0o755)
        result = self.run_backup(BACKUP_DIR=str(insecure))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("mode 0700", result.stderr)
        self.assertEqual(list(insecure.iterdir()), [])

    def test_backup_pipeline_failure_does_not_publish_partial_artifacts(self):
        result = self.run_backup(AGE_FAIL="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(self.backup_dir.iterdir()), [])

    def test_backup_rejects_symlinked_password_file(self):
        linked = self.root / "linked-pgpass"
        linked.symlink_to(self.passfile)
        result = self.run_backup(PGPASSFILE=str(linked))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("non-symlink", result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
