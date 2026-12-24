"""Regressões da segunda rodada de auditoria (24/12/2026). Dados fictícios, sem rede."""
import io
import os
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from docx import Document
from sqlalchemy import text

from exposibot import _local_datetime, ai_providers, ai_service, bible, create_app
from exposibot.extensions import db
from exposibot.models import Sermon, User
from exposibot.research_audit import ResearchRejected, audit_research, render_research
from exposibot.routes_dashboard import _add_markdown_to_docx
from exposibot.source_policy import CLASSICAL, CONTEMPORARY, SourceResult

IPB_URL = "https://ipb.org.br/content/Arquivos/A_Confissao_de_Fe_de_Westminster.pdf"
LONG_EXCERPT = "Trecho fictício com palavras suficientes para simular a busca. " * 17
SOURCES = [
    SourceResult(CLASSICAL, "IPB", "Confissão_de_Fé & [Westminster]", IPB_URL, LONG_EXCERPT, 0.9, "a"),
    SourceResult(CONTEMPORARY, "Ligonier", "Artigo", "https://learn.ligonier.org/articles/x", LONG_EXCERPT, 0.9, "b"),
]


class SecondAuditCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "RATELIMIT_ENABLED": False,
        })
        with self.app.app_context():
            db.create_all()
            user = User(name="Pessoa fictícia", email="ficticia@example.org")
            user.set_password("senha-ficticia-1")
            db.session.add(user)
            db.session.commit()
            self.user_id = user.id
        self.client = self.app.test_client()
        self.login(self.client)

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()

    def login(self, client, token="token-ficticio"):
        with client.session_transaction() as session:
            session["_user_id"] = str(self.user_id)
            session["_fresh"] = True
            session["_csrf_token"] = token

    def sermon(self, **values):
        with self.app.app_context():
            sermon = Sermon(user_id=self.user_id, **values)
            db.session.add(sermon)
            db.session.commit()
            return sermon.id

    def stored(self, sermon_id):
        with self.app.app_context():
            row = db.session.get(Sermon, sermon_id)
            return SimpleNamespace(
                reference=row.reference, outline=row.outline, notes=row.research_notes,
                status=row.status, cache=row.passage_cache,
            )

    def patch_sermon(self, sermon_id, payload):
        return self.client.patch(
            f"/api/sermons/{sermon_id}", json=payload, headers={"X-CSRFToken": "token-ficticio"}
        )

    # --- Sermões antigos ------------------------------------------------
    def test_purpose_from_first_versions_is_shown_and_survives_autosave(self):
        for old, new in (
            ("Consolação", "Pastoral/Consolador"), ("Ético/Moral", "Ético"),
            ("Consagração", "Missionário/Consagratório"),
        ):
            with self.subTest(old=old):
                sid = self.sermon(outline={"proposito_basico": old, "ict": "x"}, research_notes=[])
                page = self.client.get(f"/sermon/{sid}").text
                self.assertIn(f'<option value="{new}" selected>', page)
                self.assertEqual(
                    self.patch_sermon(sid, {"outline": {"proposito_basico": old}}).status_code, 200
                )
                self.assertEqual(self.stored(sid).outline["proposito_basico"], new)

    def test_workspace_opens_with_null_or_malformed_legacy_fields(self):
        sid = self.sermon()
        for outline, notes in (("NULL", "NULL"), ("'[]'", "'\"nota solta\"'"), ("'{\"topicos\": null}'", "'[\"x\", null]'")):
            with self.subTest(outline=outline), self.app.app_context():
                db.session.execute(text(f"UPDATE sermons SET outline={outline}, research_notes={notes}"))
                db.session.commit()
            for path in ("", "/preview", "/download.docx", "/download.md", "/research.docx"):
                self.assertEqual(self.client.get(f"/sermon/{sid}{path}").status_code, 200, path)

    def test_long_legacy_reference_does_not_block_saving(self):
        old = "Romanos 8 " + "observação " * 35
        sid = self.sermon(reference=old.strip(), research_notes=[], outline={})
        saved = self.patch_sermon(sid, {"reference": old.strip(), "outline": {"ict": "Texto novo"}})
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(self.stored(sid).outline["ict"], "Texto novo")
        self.assertEqual(self.patch_sermon(sid, {"reference": "Z" * 256}).status_code, 400)

    def test_blank_topic_does_not_mark_outline_as_started(self):
        sid = self.sermon(research_notes=[], outline={})
        self.patch_sermon(sid, {"reference": "João 3.16", "outline": {"topicos": [{}]}})
        self.assertEqual(self.stored(sid).status, "research")
        self.assertIn("Pesquisa · atualizado em", self.client.get("/dashboard").text)
        self.patch_sermon(sid, {"outline": {"topicos": [{"titulo": "Deus amou"}]}})
        self.assertEqual(self.stored(sid).status, "outline")
        self.assertIn("Esboço · atualizado em", self.client.get("/dashboard").text)

    def test_line_breaks_are_kept_on_screen_and_in_preview(self):
        sid = self.sermon(research_notes=[], outline={"ict": "Assunto: amor\nAsserção: Deus deu", "intro": "Um\n\nDois"})
        page = self.client.get(f"/sermon/{sid}").text
        for field in ("ict", "tese", "prop-especifico"):
            self.assertIn(f'<textarea id="{field}"', page)
        self.assertIn("Assunto: amor\nAsserção: Deus deu</textarea>", page)
        self.assertIn('<p class="prose">Um\n\nDois</p>', self.client.get(f"/sermon/{sid}/preview").text)

    def test_dates_use_local_time(self):
        self.assertEqual(_local_datetime(datetime(2026, 12, 25, 1, 30)), "24/12/2026 22:30")
        self.assertEqual(_local_datetime(None), "data não registrada")
        with patch.dict(os.environ, {"APP_TIMEZONE": "Fuso/Inexistente"}):
            self.assertEqual(_local_datetime(datetime(2026, 12, 25, 1, 30)), "24/12/2026 22:30")

    # --- Sessão e limites ----------------------------------------------
    def test_tab_can_recover_its_token_after_new_login(self):
        sid = self.sermon(research_notes=[], outline={})
        self.login(self.client, token="token-novo")
        self.assertEqual(self.patch_sermon(sid, {"reference": "João 1"}).status_code, 400)
        token = self.client.get("/api/session").get_json()["csrf_token"]
        self.assertEqual(token, "token-novo")
        retry = self.client.patch(
            f"/api/sermons/{sid}", json={"reference": "João 1"}, headers={"X-CSRFToken": token}
        )
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(self.app.test_client().get("/api/session").status_code, 401)

    def _limited_login(self, ip):
        client = self.limited.test_client()
        client.get("/login")
        with client.session_transaction() as session:
            token = session["_csrf_token"]
        return client.post(
            "/login", data={"email": "x@example.org", "password": "errada", "csrf_token": token},
            headers={"X-Real-IP": ip},
        ).status_code

    def test_login_limit_is_per_visitor_on_pythonanywhere_and_ignores_header_elsewhere(self):
        self.limited = create_app({
            "TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:", "RATELIMIT_ENABLED": True,
        })
        with self.limited.app_context():
            db.create_all()
        with patch("exposibot.auth.check_password_hash", return_value=False):
            with patch.dict(os.environ, {"PYTHONANYWHERE_DOMAIN": "pythonanywhere.com"}):
                codes = [self._limited_login("203.0.113.5") for _ in range(11)]
                self.assertEqual((codes[9], codes[10]), (200, 429))
                self.assertEqual(self._limited_login("203.0.113.6"), 200)
            clean = {k: v for k, v in os.environ.items() if not k.startswith("PYTHONANYWHERE_")}
            with patch.dict(os.environ, clean, clear=True):
                codes = [self._limited_login(f"198.51.100.{n}") for n in range(11)]
                self.assertEqual(codes[10], 429)

    # --- Bíblia ---------------------------------------------------------
    def test_usual_portuguese_reference_formats(self):
        for reference, expected in {
            "João 3:16": ("jo", 3, 16, 16), "João 3.16": ("jo", 3, 16, 16),
            "Jo 3,16-18": ("jo", 3, 16, 18), "Lamentações 3.40–41": ("lm", 3, 40, 41),
            "1 Co 13": ("1co", 13, None, None), "1ª Coríntios 13.4": ("1co", 13, 4, 4),
            "II Timóteo 3.16": ("2tm", 3, 16, 16), "I João 1.9": ("1jo", 1, 9, 9),
            "Êx 20": ("ex", 20, None, None), "Rm. 8.28": ("rm", 8, 28, 28),
            "Jó 1": ("job", 1, None, None), "Jo 1": ("jo", 1, None, None),
            "Cântico dos Cânticos 2": ("ct", 2, None, None), "Isaías 53": ("is", 53, None, None),
            "Judas 3": ("jd", 1, 3, 3), "Judas 1": ("jd", 1, None, None),
        }.items():
            with self.subTest(reference=reference):
                self.assertEqual(bible.parse_reference(reference), expected)
        for invalid in ("João 22", "Livro 1", "João 3.18-16", "João", "3.16", "Judas 200", "João 3.16; 4.1"):
            with self.subTest(invalid=invalid):
                self.assertIsNone(bible.parse_reference(invalid))
        for name, abbr, _chapters in bible.BOOK_CATALOG:
            self.assertEqual(bible.parse_reference(f"{name} 1")[0], abbr, name)
            self.assertEqual(bible.parse_reference(f"{abbr} 1")[0], abbr, abbr)

    def test_passage_cache_survives_saving_the_same_reference(self):
        sid = self.sermon(reference="João 1", research_notes=[], outline={})
        with patch("exposibot.bible.fetch_passage", return_value={"version": bible.VERSION, "text": "fictício"}):
            self.client.get(f"/api/passage?ref=João 3.16&sermon_id={sid}")
        self.assertEqual(self.patch_sermon(sid, {"reference": "João 3.16"}).status_code, 200)
        self.assertEqual(self.stored(sid).cache["reference"], "João 3.16")
        self.patch_sermon(sid, {"reference": "João 4"})
        self.assertIsNone(self.stored(sid).cache)

    # --- IA -------------------------------------------------------------
    def test_common_well_cited_formats_are_accepted(self):
        for answer, expected in {
            "Segundo [F1] (cf. v. 3), o autor afirma isso [F2].": "[F1] (cf. v. 3)",
            "Segundo [F1](cf. v. 3), o autor afirma isso [F2].": "[F1] (cf. v. 3)",
            "Tese sustentada pelas duas fontes [F1, F2].": "[F1] [F2]",
            "Tese sustentada pelas duas fontes [F1; f2].": "[F1] [F2]",
            "Tese sustentada pelas duas fontes【F1】【F2】.": "[F1][F2]",
            "**Contexto histórico**\n\nTese das duas fontes [F1] [F2].": "### Contexto histórico",
            "Primeira parte aqui [F1].\n\n---\n\nSegunda parte aqui [F2].": "[F2]",
        }.items():
            with self.subTest(answer=answer):
                self.assertIn(expected, audit_research(answer, SOURCES).body)
        for answer in (
            "Tese com link [F1](https://evil.example) e fonte [F2].",
            "Tese com link [F1](javascript:alert(1)) e fonte [F2].",
            "Tese com link [F1](//evil.example/a) e fonte [F2].",
        ):
            with self.subTest(link=answer):
                self.assertEqual(audit_research(answer, SOURCES).body, "Tese com link [F1] e fonte [F2].")
        with self.assertRaises(ResearchRejected):
            audit_research("**Bibliografia**\n\nObra citada pelo modelo [F1] [F2].", SOURCES)

    def test_gemini_budget_leaves_room_for_reasoning(self):
        client = Mock()
        client.interactions.create.return_value = SimpleNamespace(status="completed", output_text="ok")
        for model, key in (("gemini-3.8-flash", "thinking_level"), ("gemini-2.5-flash", "temperature")):
            with (
                self.subTest(model=model),
                patch.object(ai_providers, "gemini_client", client),
                patch.object(ai_providers, "GEMINI_MODEL", model),
            ):
                ai_service._gemini_interaction(prompt="a", system_instruction="b")
                config = client.interactions.create.call_args.kwargs["generation_config"]
                self.assertGreaterEqual(config["max_output_tokens"], 16000)
                self.assertEqual(set(config), {"max_output_tokens", key})

    def test_groq_research_request_is_reduced_but_keeps_every_source(self):
        with (
            patch.object(ai_providers, "gemini_client", None),
            patch.object(ai_providers, "groq_client", object()),
            patch.object(ai_service, "retrieve_reformed_sources", return_value=(SOURCES * 3)),
            patch.object(ai_providers, "_call_groq", return_value="Tese das duas fontes [F1] [F2].") as groq,
        ):
            ai_service.generate_research("Analise", "Romans 8")
        system, content = groq.call_args.args
        self.assertEqual(content.count('"id": "F'), 6)
        self.assertLess(len(system) + len(content), 14500)

    # --- Word -----------------------------------------------------------
    def test_word_export_keeps_links_and_plain_characters(self):
        result = render_research(audit_research("Tese das duas fontes [F1] [F2].", SOURCES))
        document = Document()
        _add_markdown_to_docx(document, result + "\n\nPalavra _hesed_ e **graça** em snake_case_x.")
        output = io.BytesIO()
        document.save(output)
        lines = [p.text for p in Document(io.BytesIO(output.getvalue())).paragraphs]
        reference = next(line for line in lines if line.startswith("[F1]"))
        self.assertIn(IPB_URL, reference)
        self.assertIn("Confissão_de_Fé & [Westminster]", reference)
        self.assertIn("Palavra hesed e graça em snake_case_x.", lines)

    def test_layout_has_fallback_and_contrasting_focus(self):
        root = Path(__file__).resolve().parent.parent / "static" / "css"
        self.assertIn("height: calc(100vh - 54px);", (root / "workspace.css").read_text(encoding="utf-8"))
        self.assertIn("outline: 2px solid var(--accent-deep);", (root / "app.css").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
