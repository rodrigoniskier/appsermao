import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from scripts.backup_sqlite import backup_sqlite


class DeploymentBackupTests(unittest.TestCase):
    def test_snapshot_includes_committed_wal_and_rejects_uncommitted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root / "source.db"
            conn = sqlite3.connect(original)
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("CREATE TABLE sample (value TEXT)")
                conn.execute("INSERT INTO sample VALUES ('committed')")
                conn.commit()
                conn.execute("INSERT INTO sample VALUES ('not committed')")
                # Online backup must capture the committed view while the writer is open.
                target = backup_sqlite(original, root / "backups")
                # "with connect()" só encerra a transação. Em discos de rede (PythonAnywhere),
                # apagar um arquivo ainda aberto deixa um resto oculto e a pasta não sai.
                with closing(sqlite3.connect(target)) as copy:
                    self.assertEqual(copy.execute("SELECT value FROM sample").fetchall(), [("committed",)])
                    self.assertEqual(copy.execute("PRAGMA quick_check").fetchone(), ("ok",))
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)
                self.assertNotEqual(target, original)
            finally:
                conn.rollback()
                conn.close()

    def test_baseline_migration_preserves_existing_synthetic_sermon(self):
        from flask_migrate import upgrade
        from exposibot import create_app
        from exposibot.extensions import db
        from exposibot.models import User, Sermon
        from sqlalchemy import text
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / "legacy.db"
            app = create_app({
                "TESTING": True,
                "SECRET_KEY": "synthetic-only-deploy-regression",
                "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database}",
                "RATELIMIT_ENABLED": False,
            })
            with app.app_context():
                db.create_all()
                user = User(name="Autor fictício", email="fixture@example.invalid")
                user.set_password("synthetic-fixture-password")
                db.session.add(user)
                db.session.flush()
                sermon = Sermon(user_id=user.id, reference="João 1:1",
                                research_notes=[{"tipo": "manual", "markdown": "Nota fictícia"}],
                                outline={"tese": "Tese fictícia"})
                db.session.add(sermon)
                db.session.commit()
                sermon_id = sermon.id
                # This models an existing v1 schema without Alembic registration.
                upgrade(directory=str(Path(__file__).resolve().parents[1] / "migrations"))
                db.session.expire_all()
                stored = db.session.get(Sermon, sermon_id)
                self.assertEqual(stored.research_notes, [{"tipo": "manual", "markdown": "Nota fictícia"}])
                self.assertEqual(stored.outline, {"tese": "Tese fictícia"})
                self.assertEqual(db.session.execute(text("SELECT version_num FROM alembic_version")).scalar_one(),
                                 "20260908_01")
                db.session.remove()
                # Fecha o arquivo antes de a pasta temporária ser apagada (discos de rede).
                db.engine.dispose()

    def test_missing_original_does_not_create_empty_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                backup_sqlite(root / "absent.db", root / "backups")
            self.assertFalse((root / "backups").exists())


if __name__ == "__main__":
    unittest.main()
