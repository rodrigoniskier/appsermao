"""Consistent SQLite snapshot of the resolved application database.

Never prints the database URL, credentials, or contents. Run from the project
root with the deployed virtualenv. An existing database is expected by default.
"""
import argparse
import os
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import tempfile
from time import monotonic


def backup_sqlite(source: Path, directory: Path) -> Path:
    """Use the online backup API, including committed WAL data."""
    source = source.resolve(strict=True)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    fd, name = tempfile.mkstemp(prefix=f"exposibot_{stamp}_", suffix=".db", dir=directory)
    os.close(fd)
    destination = Path(name)
    try:
        deadline = monotonic() + 120
        def check_progress(_status, _remaining, _total):
            if monotonic() > deadline:
                raise TimeoutError("O backup excedeu o tempo-limite; tente novamente quando o banco estiver ocioso.")
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=10)) as current:
            with closing(sqlite3.connect(destination, timeout=10)) as snapshot:
                current.backup(snapshot, pages=256, sleep=0.05, progress=check_progress)
                result = snapshot.execute("PRAGMA quick_check").fetchone()
                if result != ("ok",):
                    raise RuntimeError("O snapshot não passou na verificação de integridade.")
        os.chmod(destination, 0o600)
        return destination
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--allow-new-db", action="store_true")
    parser.add_argument("--external-db-backup-confirmed", action="store_true")
    args = parser.parse_args()
    from app import app
    from exposibot.extensions import db

    with app.app_context():
        url = db.engine.url
        if url.get_backend_name() != "sqlite":
            if not args.external_db_backup_confirmed:
                raise SystemExit("Banco externo: faça e valide seu backup primeiro. "
                                 "Só depois execute com --external-db-backup-confirmed.")
            print("Banco externo: confirmação explícita de backup recebida.")
            return
        if not url.database or url.database == ":memory:" or url.query.get("uri"):
            raise SystemExit("Banco SQLite de produção não é um arquivo local regular.")
        path = Path(url.database)
        if not path.is_file():
            if args.allow_new_db and not path.exists():
                print("Primeira instalação explicitamente autorizada; banco ainda não existe.")
                return
            raise SystemExit("Banco SQLite não encontrado. Confira DATABASE_URL e caminho "
                             "do banco original; a atualização foi interrompida.")
        result = backup_sqlite(path, Path(app.root_path).parent / "backups")
        print(f"Backup SQLite íntegro: backups/{result.name}")


if __name__ == "__main__":
    main()
