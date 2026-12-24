import unittest
from unittest.mock import patch

from exposibot import bible, create_app
from exposibot.extensions import db
from exposibot.models import Sermon, User


class BibleApiTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key",
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "RATELIMIT_ENABLED": False,
                "SESSION_COOKIE_SECURE": False,
            }
        )
        self.client = self.app.test_client()
        with self.app.app_context():
            db.create_all()
            user = User(name="Teste", email="bible@example.com")
            user.set_password("password123")
            db.session.add(user)
            db.session.commit()
            self.user_id = user.id

        token = self._csrf("/login")
        self.client.post(
            "/login",
            data={
                "email": "bible@example.com",
                "password": "password123",
                "csrf_token": token,
            },
        )
        token = self._csrf("/dashboard")
        response = self.client.post("/sermon/new", data={"csrf_token": token})
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            self.sermon_id = Sermon.query.one().id

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def _csrf(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        with self.client.session_transaction() as session:
            return session["_csrf_token"]

    def test_catalog_exposes_book_and_chapter_metadata(self):
        response = self.client.get("/api/bible/catalog")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        romans = next(book for book in payload["books"] if book["abbr"] == "rm")
        self.assertEqual(romans["name"], "Romanos")
        self.assertEqual(romans["chapters"], 16)

    def test_passage_is_cached_per_sermon(self):
        result = {"version": bible.VERSION, "text": "1. Portanto, agora já não há condenação..."}
        with patch("exposibot.routes_api.bible.fetch_passage", return_value=result) as fetch_passage:
            url = f"/api/passage?ref=Romanos%208:1&sermon_id={self.sermon_id}"
            first = self.client.get(url)
            second = self.client.get(url)

        self.assertEqual(first.status_code, 200)
        self.assertFalse(first.get_json()["cached"])
        self.assertTrue(second.get_json()["cached"])
        fetch_passage.assert_called_once_with("Romanos 8:1")

        with self.app.app_context():
            cache = db.session.get(Sermon, self.sermon_id).passage_cache
            self.assertEqual(cache["reference"], "Romanos 8:1")
            self.assertEqual(cache["version"], bible.VERSION)

    def test_passage_appears_without_any_network(self):
        with patch("socket.socket.connect", side_effect=AssertionError("tentou usar a rede")):
            for reference, expected in {
                "João 3:16": "16. Porque Deus amou o mundo de tal maneira",
                "João 3.16": "16. Porque Deus amou o mundo de tal maneira",
                "Salmos 23": "1. O SENHOR é meu pastor, nada me faltará.",
                "Judas 3": "3. Amados",
                "1 Coríntios 13:4-7": "7. ",
            }.items():
                with self.subTest(reference=reference):
                    payload = self.client.get("/api/passage", query_string={
                        "ref": reference, "sermon_id": self.sermon_id,
                    }).get_json()
                    self.assertIn(expected, payload["text"])
                    self.assertEqual(payload["version"], "Bíblia Livre")
            chapter = self.client.get("/api/bible/chapter?book=rm&chapter=8").get_json()
            self.assertEqual([verse["number"] for verse in chapter["verses"]], list(range(1, 40)))

    def test_text_saved_from_the_old_service_is_replaced(self):
        with self.app.app_context():
            db.session.get(Sermon, self.sermon_id).passage_cache = {
                "reference": "João 3:16", "version": "NVI", "text": "16. texto antigo fictício",
            }
            db.session.commit()
        payload = self.client.get(f"/api/passage?ref=João 3:16&sermon_id={self.sermon_id}").get_json()
        self.assertEqual(payload["version"], "Bíblia Livre")
        self.assertNotIn("fictício", payload["text"])

    def test_errors_explain_what_to_fix(self):
        payload = self.client.get("/api/passage?ref=João 3:16-40").get_json()
        self.assertIn("João 3 tem 36 versículos", payload["error"])
        response = self.client.get("/api/passage?ref=Livro Inexistente 3")
        self.assertEqual(response.status_code, 400)
        self.assertIn("João 3:16", response.get_json()["error"])

    def test_translation_is_complete_and_credited(self):
        total = 0
        for name, abbr, chapters in bible.BOOK_CATALOG:
            data = bible._load_book(abbr)
            self.assertEqual(len(data), chapters, name)
            for number, verses in enumerate(data, 1):
                self.assertTrue(verses, f"{name} {number}")
                for verse in verses:
                    self.assertTrue(verse.strip() and len(verse) < 1000, f"{name} {number}")
                    self.assertNotRegex(verse, r"[\\*<>{}]", f"{name} {number}")
            total += sum(map(len, data))
        self.assertEqual(total, 31102)
        page = self.client.get(f"/sermon/{self.sermon_id}").get_data(as_text=True)
        self.assertIn("Diego Santos, Mario Sérgio e Marco Teles", page)
        self.assertIn("creativecommons.org/licenses/by/3.0/br", page)

    def test_reference_change_invalidates_passage_cache(self):
        with self.app.app_context():
            sermon = db.session.get(Sermon, self.sermon_id)
            sermon.reference = "Romanos 8:1"
            sermon.passage_cache = {
                "reference": "Romanos 8:1",
                "version": "NVI",
                "text": "texto",
            }
            db.session.commit()

        token = self._csrf(f"/sermon/{self.sermon_id}")
        response = self.client.patch(
            f"/api/sermons/{self.sermon_id}",
            json={"reference": "Romanos 8:2"},
            headers={"X-CSRFToken": token},
        )
        self.assertEqual(response.status_code, 200)
        with self.app.app_context():
            sermon = db.session.get(Sermon, self.sermon_id)
            self.assertIsNone(sermon.passage_cache)


if __name__ == "__main__":
    unittest.main()
