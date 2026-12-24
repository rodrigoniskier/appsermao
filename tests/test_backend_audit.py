"""Regression tests for the 2026-12 backend audit; no live providers or production database."""
import os
import unittest
from io import BytesIO
from unittest.mock import patch

from docx import Document

from exposibot import create_app, bible
from exposibot.extensions import db, limiter
from exposibot.models import Sermon
from exposibot.security import AUDIT_NOTICE


class BackendAudit(unittest.TestCase):
    def setUp(self):
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "synthetic-test-key",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "RATELIMIT_ENABLED": False,
        })
        self.client = self.app.test_client()
        with self.app.app_context():
            db.create_all()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def csrf(self, path="/register"):
        self.client.get(path)
        with self.client.session_transaction() as sess:
            return sess["_csrf_token"]

    def register(self, email="synthetic@example.org"):
        token = self.csrf()
        res = self.client.post("/register", data={
            "name": "Synthetic user", "email": email,
            "password": "nonreal-password", "csrf_token": token,
        })
        self.assertEqual(res.status_code, 302)
        return self.headers()

    def headers(self):
        with self.client.session_transaction() as sess:
            return {"X-CSRFToken": sess["_csrf_token"]}

    def new_sermon(self):
        csrf = self.headers()["X-CSRFToken"]
        res = self.client.post("/sermon/new", data={"csrf_token": csrf})
        self.assertEqual(res.status_code, 302)
        sid = int(res.headers["Location"].rsplit("/", 1)[-1])
        with self.app.app_context():
            sermon = db.session.get(Sermon, sid)
            revision = sermon.updated_at.isoformat()
        return sid, revision

    def test_test_factory_does_not_use_production_configuration(self):
        with patch.dict(os.environ, {
            "APP_ENV": "production", "DATABASE_URL": "sqlite:////tmp/not-a-real-production.sqlite",
            "SECRET_KEY": "production-placeholder",
        }), patch("exposibot._load_environment") as dotenv, patch("exposibot._load_or_create_secret_key") as secret:
            other = create_app({"TESTING": True, "RATELIMIT_ENABLED": False})
            dotenv.assert_not_called()
            secret.assert_not_called()
            self.assertNotEqual(other.config["SECRET_KEY"], "production-placeholder")
            self.assertEqual(other.config["SQLALCHEMY_DATABASE_URI"], "sqlite:///:memory:")

    def test_disabled_registration_blocks_new_users_and_preserves_existing_login(self):
        self.register()
        self.client.post("/logout", data={"csrf_token": self.headers()["X-CSRFToken"]})
        self.app.config["ALLOW_REGISTRATION"] = False
        self.assertEqual(self.client.get("/register").status_code, 403)
        token = self.csrf("/login")
        response = self.client.post("/register", data={
            "name": "Not registered", "email": "blocked@example.org",
            "password": "synthetic-password", "csrf_token": token,
        })
        self.assertEqual(response.status_code, 403)
        response = self.client.post("/login", data={
            "email": "synthetic@example.org", "password": "nonreal-password",
            "csrf_token": token,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/dashboard").status_code, 200)

    def test_production_key_blank_is_rejected_without_reading_local_file(self):
        from exposibot import _load_or_create_secret_key
        with patch.dict(os.environ, {"APP_ENV": "production", "SECRET_KEY": "   "}):
            with self.assertRaises(RuntimeError):
                _load_or_create_secret_key("/tmp/not-a-real-key-path")

    def test_login_required_api_uses_json_and_private_cache(self):
        res = self.client.get("/api/bible/catalog")
        self.assertEqual(res.status_code, 401)
        self.assertIn("Sessão expirada", res.json["error"])
        self.assertIn("no-store", res.headers["Cache-Control"])
        expired = self.client.post("/api/analyze", json={"texto": "Romanos 8:1"})
        self.assertEqual(expired.status_code, 401)
        self.assertIn("Sessão expirada", expired.json["error"])

    def test_nonascii_csrf_rejected_not_500(self):
        self.client.get("/register")
        res = self.client.post("/register", data={"csrf_token": "não-é-ascii"})
        self.assertEqual(res.status_code, 400)

    def test_malformed_json_types_are_rejected_before_provider_call(self):
        headers = self.register()
        sid, _ = self.new_sermon()
        cases = [
            ("post", "/api/analyze", ["bad"]),
            ("post", "/api/analyze", {"texto": ["bad"], "tipo": "Contexto Canônico"}),
            ("post", "/api/analyze", {"texto": "Romanos 8:1", "tipo": ["bad"]}),
            ("post", "/api/suggest_sermon", {"notes": "notas", "reference": {"bad": 1}}),
            ("post", "/api/suggest_sermon", {"notes": "   "}),
            ("patch", f"/api/sermons/{sid}", {"reference": True}),
            ("patch", f"/api/sermons/{sid}", {"outline": {"ict": "bad\x00value"}}),
            ("patch", f"/api/sermons/{sid}", {"research_notes": [{"tipo": "x", "markdown": "m", "unexpected": {"arbitrary": "value"}}]}),
        ]
        with patch("exposibot.routes_api.ai_service.generate_research") as search, patch("exposibot.routes_api.ai_service.generate_sermon_json") as suggest:
            for method, url, payload in cases:
                with self.subTest(url=url, payload=payload):
                    res = getattr(self.client, method)(url, json=payload, headers=headers)
                    self.assertEqual(res.status_code, 400)
                    self.assertIn("error", res.json)
            search.assert_not_called()
            suggest.assert_not_called()

    def test_optimistic_revision_rejects_stale_autosave_and_preserves_data(self):
        headers = self.register()
        sid, revision = self.new_sermon()
        url = f"/api/sermons/{sid}"
        first = self.client.patch(url, json={"reference": "Romanos 8:1", "expected_updated_at": revision}, headers=headers)
        self.assertEqual(first.status_code, 200)
        self.assertNotEqual(first.json["updated_at"], revision)
        stale = self.client.patch(url, json={"reference": "Romanos 8:2", "expected_updated_at": revision}, headers=headers)
        self.assertEqual(stale.status_code, 409)
        with self.app.app_context():
            self.assertEqual(db.session.get(Sermon, sid).reference, "Romanos 8:1")
        second = self.client.patch(url, json={"reference": "Romanos 8:3", "expected_updated_at": first.json["updated_at"]}, headers=headers)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(self.client.patch(url, json={"reference": "Jó 1", "outline": []}, headers=headers).status_code, 400)
        with self.app.app_context():
            self.assertEqual(db.session.get(Sermon, sid).reference, "Romanos 8:3")

    def test_cached_passage_does_not_change_autosave_revision(self):
        headers = self.register()
        sid, revision = self.new_sermon()
        with patch("exposibot.routes_api.bible.fetch_passage", return_value={"version": "NVI", "text": "texto sintético"}):
            res = self.client.get(f"/api/passage?ref=Romanos+8:1&sermon_id={sid}")
        self.assertEqual(res.status_code, 200)
        with self.app.app_context():
            self.assertEqual(db.session.get(Sermon, sid).updated_at.isoformat(), revision)
        res = self.client.patch(f"/api/sermons/{sid}", json={"reference": "Romanos 8:1", "expected_updated_at": revision}, headers=headers)
        self.assertEqual(res.status_code, 200)

    def test_cross_account_objects_not_visible_or_writable(self):
        self.register("first@example.org")
        sid, _ = self.new_sermon()
        self.client.post("/logout", data={"csrf_token": self.headers()["X-CSRFToken"]})
        self.register("second@example.org")
        for endpoint in (f"/sermon/{sid}", f"/sermon/{sid}/preview", f"/sermon/{sid}/download.docx", f"/sermon/{sid}/download.md", f"/sermon/{sid}/research.docx", f"/api/passage?ref=Romanos+8&sermon_id={sid}"):
            self.assertEqual(self.client.get(endpoint).status_code, 404)
        headers = self.headers()
        self.assertEqual(self.client.patch(f"/api/sermons/{sid}", json={"reference": "Teste"}, headers=headers).status_code, 404)
        self.assertEqual(self.client.post(f"/sermon/{sid}/delete", data={"csrf_token": headers["X-CSRFToken"]}).status_code, 404)
        self.assertEqual(self.client.patch("/api/sermons/99999999999999999999", json={"reference": "Teste"}, headers=headers).status_code, 404)

    def test_exports_have_audit_notice_and_are_safe_with_legacy_control_text(self):
        headers = self.register()
        sid, _ = self.new_sermon()
        result = self.client.patch(f"/api/sermons/{sid}", json={
            "reference": "Romanos 8:1",
            "outline": {"ict": "<script>alert(1)</script>"},
            "research_notes": [{"tipo": "Pesquisa", "markdown": "### Contexto legado\n\n**Nota** sintética\n\n- [Referência](https://example.org/fonte)"}],
        }, headers=headers)
        self.assertEqual(result.status_code, 200)
        # Simulate a legacy record persisted before control-character validation.
        with self.app.app_context():
            sermon = db.session.get(Sermon, sid)
            sermon.outline = {"ict": "legado\x00<script>alert(1)</script>"}
            db.session.commit()
        for path in ("download.docx", "research.docx"):
            result = self.client.get(f"/sermon/{sid}/{path}")
            self.assertEqual(result.status_code, 200)
            document = Document(BytesIO(result.data))
            paragraphs = "\n".join(p.text for p in document.paragraphs)
            self.assertIn(AUDIT_NOTICE, paragraphs)
            if path == "research.docx":
                self.assertIn("Contexto legado", paragraphs)
                self.assertIn("Referência (https://example.org/fonte)", paragraphs)
                self.assertTrue(any(run.bold and run.text == "Nota" for paragraph in document.paragraphs for run in paragraph.runs))
                self.assertTrue(any(p.style.name == "List Bullet" for p in document.paragraphs))
        markdown = self.client.get(f"/sermon/{sid}/download.md").get_data(as_text=True)
        self.assertIn(AUDIT_NOTICE, markdown)
        self.assertNotIn("<script>", markdown)
        with self.app.app_context():
            self.assertIn("\x00", db.session.get(Sermon, sid).outline["ict"])
            self.assertIn("**Nota** sintética", db.session.get(Sermon, sid).research_notes[0]["markdown"])

    def test_invalid_biblical_references_do_not_trigger_network(self):
        self.register()
        with patch("exposibot.routes_api.bible.fetch_passage") as fetch:
            for ref in ("Romanos 0", "Romanos 17", "Romanos 8:3-1", "Romanos 8:0", "Romanos 8:999"):
                res = self.client.get("/api/passage", query_string={"ref": ref})
                self.assertEqual(res.status_code, 400)
            fetch.assert_not_called()


class RateLimitAudit(unittest.TestCase):
    def test_ai_rate_limit_stays_with_account_when_ip_changes(self):
        app = create_app({
            "TESTING": True, "SECRET_KEY": "synthetic-rate-limit-test-key",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "RATELIMIT_ENABLED": True,
            "RATELIMIT_STORAGE_URI": "memory://",
        })
        client = app.test_client()
        with app.app_context():
            db.create_all()
            limiter.reset()
        try:
            client.get("/register")
            with client.session_transaction() as sess:
                csrf = sess["_csrf_token"]
            register = client.post("/register", data={
                "name": "Synthetic", "email": "limits@example.org",
                "password": "synthetic-password", "csrf_token": csrf,
            })
            self.assertEqual(register.status_code, 302)
            with client.session_transaction() as sess:
                headers = {"X-CSRFToken": sess["_csrf_token"]}
            with patch("exposibot.routes_api.ai_service.generate_research", return_value=("nota fictícia", "mock")) as search:
                for number in range(12):
                    response = client.post(
                        "/api/analyze", json={"texto": "Romanos 8:1", "tipo": "Contexto Canônico"},
                        headers=headers, environ_overrides={"REMOTE_ADDR": f"192.0.2.{number+1}"},
                    )
                    self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
                blocked = client.post(
                    "/api/analyze", json={"texto": "Romanos 8:1", "tipo": "Contexto Canônico"},
                    headers=headers, environ_overrides={"REMOTE_ADDR": "192.0.2.99"},
                )
                self.assertEqual(blocked.status_code, 429)
                self.assertEqual(search.call_count, 12)
        finally:
            with app.app_context():
                limiter.reset()
                db.drop_all()


class BibleValidation(unittest.TestCase):
    def test_invalid_chapter_data_rejected(self):
        mock_result = type("Response", (), {"status_code": 200, "raise_for_status": lambda self: None})
        for payload in ([], {"verses": [{"number": 1, "text": None}]},
                        {"verses": [{"number": 1, "text": "a"}, {"number": 1, "text": "b"}]}):
            response = mock_result()
            response.json = lambda payload=payload: payload
            with patch("exposibot.bible.requests.get", return_value=response):
                self.assertIsNone(bible.fetch_chapter("rm", 8))

    def test_partial_selected_interval_is_not_presented_as_full_text(self):
        chapter = {"verses": [{"number": 1, "text": "texto"}, {"number": 3, "text": "outro texto"}]}
        with patch("exposibot.bible.fetch_chapter", return_value=chapter):
            self.assertIsNone(bible.fetch_passage("Romanos 8:1-3"))
            self.assertEqual(bible.fetch_passage("Romanos 8:1")["text"], "1. texto")


if __name__ == "__main__":
    unittest.main()
