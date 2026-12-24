"""End-to-end API pipeline with synthetic excerpts and no external API calls."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from exposibot import create_app, ai_providers
from exposibot.extensions import db

CLASSIC_URL = "https://ccel.org/ccel/calvin/calcom34.ix.iii.html"
MODERN_URL = "https://learn.ligonier.org/articles/fictitious-test-slug"
BAD_URL = "https://ccel.org/ccel/not-author/fake.html"

def snippet(url, title):
    return {
        "url": url, "title": title, "score": 0.92,
        "content": "Trecho sintético de teste; não constitui citação de autor real. "
                   "A finalidade é verificar seleção e rastreabilidade da fonte.",
    }


class ResearchPipelineIntegration(unittest.TestCase):
    def setUp(self):
        self.app = create_app({"TESTING": True, "RATELIMIT_ENABLED": False})
        self.client = self.app.test_client()
        with self.app.app_context():
            db.create_all()
        response = self.client.get("/register")
        self.assertEqual(response.status_code, 200)
        with self.client.session_transaction() as session:
            token = session["_csrf_token"]
        result = self.client.post("/register", data={
            "csrf_token": token, "name": "Autor fictício",
            "email": "pipeline@example.invalid", "password": "SyntheticOnlyPass2026",
        })
        self.assertEqual(result.status_code, 302)
        self.client.get("/dashboard")
        with self.client.session_transaction() as session:
            self.headers = {"X-CSRFToken": session["_csrf_token"]}

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def query(self):
        return self.client.post("/api/analyze", headers=self.headers,
                                json={"texto": "João 3:16", "tipo": "Contexto Canônico"})

    def test_evidence_roundtrip_at_the_actual_authenticated_api(self):
        search = Mock()
        search.search.side_effect = [
            {"results": [snippet(BAD_URL, "Fora da política"), snippet(CLASSIC_URL, "Clássico fictício")]},
            {"results": [snippet(MODERN_URL, "Contemporâneo fictício")]},
        ]
        model = Mock()
        model.interactions.create.return_value = SimpleNamespace(
            status="completed",
            output_text="Comparação sintética: a primeira perspectiva está em [F1]. "
                        "A segunda perspectiva está em [F2].",
        )
        with patch.object(ai_providers, "tavily_client", search), \
             patch.object(ai_providers, "gemini_client", model), \
             patch.object(ai_providers, "groq_client", None):
            result = self.query()
        self.assertEqual(result.status_code, 200, result.get_json())
        payload = result.get_json()
        self.assertEqual(search.search.call_count, 2)
        self.assertEqual(model.interactions.create.call_count, 1)
        call = model.interactions.create.call_args.kwargs
        self.assertNotIn("tools", call)
        self.assertNotIn("Fora da política", call["input"])
        self.assertIn("Clássico fictício", call["input"])
        self.assertIn("Contemporâneo fictício", call["input"])
        self.assertIn(CLASSIC_URL, payload["markdown"])
        self.assertIn(MODERN_URL, payload["markdown"])
        self.assertIn('href="' + CLASSIC_URL + '"', payload["html"])
        self.assertNotIn(BAD_URL, payload["markdown"])
        self.assertIn("revisão humana", payload["markdown"].lower())
        self.assertEqual(payload["provider"], "gemini")

    def test_missing_category_never_calls_model_or_returns_analysis(self):
        search = Mock()
        search.search.side_effect = [
            {"results": [snippet(CLASSIC_URL, "Clássico fictício")]},
            {"results": [snippet(BAD_URL, "Fora da política")]},
            {"results": []},
        ]
        model = Mock()
        with patch.object(ai_providers, "tavily_client", search), \
             patch.object(ai_providers, "gemini_client", model), \
             patch.object(ai_providers, "groq_client", None):
            result = self.query()
        self.assertEqual(result.status_code, 503)
        self.assertNotIn("markdown", result.get_json())
        model.interactions.create.assert_not_called()


if __name__ == "__main__":
    unittest.main()
