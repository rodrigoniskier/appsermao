"""Teste opcional do salvamento automático, sem navegador (Node.js + jsdom).

Em uma pasta fora do repositório: npm install jsdom
Depois, na raiz do projeto: NODE_PATH=/pasta/node_modules python -m tests.workspace_dom_check
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from exposibot import create_app
from exposibot.extensions import db
from exposibot.models import Sermon, User

ROOT = Path(__file__).resolve().parent.parent


def main():
    app = create_app({
        "TESTING": True, "RATELIMIT_ENABLED": False, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
    })
    with app.app_context():
        db.create_all()
        user = User(name="Pessoa fictícia", email="ficticia@example.org", password_hash="x")
        db.session.add(user)
        db.session.flush()
        sermon = Sermon(user_id=user.id, reference="", research_notes=[], outline={})
        db.session.add(sermon)
        db.session.commit()
        user_id, sermon_id = user.id, sermon.id
    client = app.test_client()
    with client.session_transaction() as session:
        session.update({"_user_id": str(user_id), "_fresh": True, "_csrf_token": "antigo"})
    with tempfile.TemporaryDirectory() as folder:
        page = Path(folder) / "workspace.html"
        page.write_text(client.get(f"/sermon/{sermon_id}").text, encoding="utf-8")
        script = ROOT / "static" / "js" / "workspace.js"
        return subprocess.run(
            ["node", str(ROOT / "tests" / "workspace_dom_check.cjs"), str(page), str(script)],
            env=dict(os.environ), timeout=60,
        ).returncode


if __name__ == "__main__":
    sys.exit(main())
