"""Análises recusadas em produção (24/12/2026): formatos reais de resposta, sem rede e sem dados pessoais."""
import io
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock, patch

from exposibot import ai_providers, ai_service, create_app
from exposibot.extensions import db
from exposibot.models import User
from exposibot.research_audit import (
    GAP_LABEL, MAX_BODY_CHARS, ResearchRejected, audit_research, has_link, render_research,
)
from exposibot.routes_api import PROMPTS
from exposibot.source_policy import CLASSICAL, CONTEMPORARY, SourceResult

EXCERPT = "Trecho fictício com palavras suficientes para simular a busca. " * 10
SOURCES = [
    SourceResult(CLASSICAL, "CCEL — Calvino", "Clássico fictício 1", "https://ccel.org/ccel/calvin/a.html", EXCERPT, 0.9, "a"),
    SourceResult(CLASSICAL, "CCEL — Owen", "Clássico fictício 2", "https://ccel.org/ccel/owen/b.html", EXCERPT, 0.8, "b"),
    SourceResult(CONTEMPORARY, "Ligonier", "Artigo fictício 1", "https://learn.ligonier.org/articles/c", EXCERPT, 0.9, "c"),
    SourceResult(CONTEMPORARY, "RTS", "Artigo fictício 2", "https://rts.edu/resources/d", EXCERPT, 0.8, "d"),
]
CLASSIC = "A leitura clássica fictícia apresenta a passagem como promessa"
MODERN = "A leitura contemporânea fictícia destaca o contexto imediato"

# Uma resposta por formato que os modelos costumam devolver; "INVENTADO" nunca pode chegar à tela.
ANSWERS = {
    "introdução e conclusão sem fonte": (
        f"INVENTADO: esta análise examina a passagem.\n\n### Dados\n\n{CLASSIC} [F1].\n\n{MODERN} [F3].\n\n"
        "### Síntese\n\nINVENTADO: em suma, tudo converge."
    ),
    "lacuna declarada": (
        f"{CLASSIC} [F1].\n\n{MODERN} [F4].\n\nOs trechos recuperados não informam a topografia da região."
    ),
    "fonte inventada em um parágrafo": f"{CLASSIC} [F1].\n\n{MODERN} [F3].\n\nINVENTADO [F9].",
    "bibliografia escrita pelo modelo": (
        f"{CLASSIC} [F1].\n\n{MODERN} [F3].\n\n### Referências Consultadas\n\n[F1] INVENTADO\n\n[F3] INVENTADO"
    ),
    "listas": f"Os dados principais são:\n\n- **Clássica:** {CLASSIC} [F1].\n- {MODERN} [F3].\n- INVENTADO sem fonte.",
    "tabela": f"| Leitura | Conteúdo |\n|---|---|\n| Clássica | {CLASSIC} [F1] |\n| Contemporânea | {MODERN} [F3] |",
    "marcadores com rótulo": f"{CLASSIC} (F1).\n\n{MODERN} [Fontes F3 e F4].",
    "intervalo": f"{CLASSIC}, e {MODERN.lower()} [F1-F4].",
    "marcador do Groq": f"{CLASSIC}【F1†L1-L3】.\n\n{MODERN}【F3】.",
    "marcador com link": f"{CLASSIC} [F1](https://evil.example/x).\n\n{MODERN} <sup>[F3]</sup>.",
    "referência bíblica entre colchetes": f"{CLASSIC} [Filipenses 2.6-11] [F1].\n\n{MODERN} [Fp 2] [F3].",
    "resposta muito longa": f"{CLASSIC} [F1].\n\n{MODERN} [F3].\n\n" + "\n\n".join(
        f"Parágrafo fictício {number} com desenvolvimento extenso do argumento. " * 5 + "[F2]" for number in range(80)
    ),
}


class LensProviderMatrix(unittest.TestCase):
    """Cada lente, em cada provedor, pela mesma rota usada na tela."""

    def setUp(self):
        self.app = create_app({
            "TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:", "RATELIMIT_ENABLED": False,
        })
        with self.app.app_context():
            db.create_all()
            user = User(name="Pessoa fictícia", email="ficticia@example.org")
            user.set_password("senha-ficticia-1")
            db.session.add(user)
            db.session.commit()
            user_id = user.id
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session.update({"_user_id": str(user_id), "_fresh": True, "_csrf_token": "token-ficticio"})
        self.addCleanup(self._close)

    def _close(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()

    def analyze(self, lens, *, gemini=None, groq=None, sources=SOURCES):
        def gemini_client(answer):
            client = Mock()
            client.interactions.create.side_effect = answer if isinstance(answer, (list, Exception)) else None
            client.interactions.create.return_value = SimpleNamespace(status="completed", output_text=answer)
            return client

        def groq_client(answer):
            client = Mock()
            client.chat.completions.create.side_effect = answer if isinstance(answer, Exception) else None
            client.chat.completions.create.return_value = SimpleNamespace(
                choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=answer))]
            )
            return client

        self.gemini = gemini_client(gemini) if gemini is not None else None
        self.groq = groq_client(groq) if groq is not None else None
        with (
            patch.object(ai_service, "retrieve_reformed_sources", return_value=sources),
            patch.object(ai_providers, "gemini_client", self.gemini),
            patch.object(ai_providers, "groq_client", self.groq),
            self.assertLogs("exposibot", "WARNING") as logs,
        ):
            ai_service.logger.warning("início")
            response = self.client.post(
                "/api/analyze", headers={"X-CSRFToken": "token-ficticio"}, json={"texto": "João 3:16", "tipo": lens},
            )
        self.logs = "\n".join(logs.output)
        return response

    def test_every_lens_and_provider_shows_the_traceable_part(self):
        for lens in PROMPTS:
            for provider in ("gemini", "groq"):
                for name, answer in ANSWERS.items():
                    with self.subTest(lens=lens, provider=provider, formato=name):
                        response = self.analyze(lens, **{provider: answer})
                        payload = response.get_json()
                        self.assertEqual(response.status_code, 200, payload)
                        self.assertEqual(payload["provider"], provider)
                        text = payload["markdown"]
                        self.assertIn(CLASSIC, text)
                        self.assertIn(MODERN.lower(), text.lower())
                        self.assertNotIn("INVENTADO", text)
                        self.assertNotIn("evil", text + payload["html"])
                        self.assertNotIn("[F9]", text)
                        self.assertIn("https://ccel.org/ccel/calvin/a.html", text)
                        self.assertNotIn(CLASSIC, self.logs)

    def test_untraceable_answer_gets_one_correction_and_then_a_reason(self):
        response = self.analyze("Contexto Canônico", gemini="Resposta fictícia sem nenhuma fonte.")
        self.assertEqual(response.status_code, 503)
        payload = response.get_json()
        self.assertIn("nenhum parágrafo indicou a fonte", payload["error"])
        self.assertNotIn("evidence_missing", payload)
        self.assertEqual(self.gemini.interactions.create.call_count, 2)
        self.assertIn("motivo=sem_marcador", self.logs)
        self.assertNotIn("fictícia", self.logs)

        answers = [
            SimpleNamespace(status="completed", output_text="Resposta fictícia sem nenhuma fonte."),
            SimpleNamespace(status="completed", output_text=f"{CLASSIC} [F1].\n\n{MODERN} [F3]."),
        ]
        response = self.analyze("Contexto Canônico", gemini=answers)
        self.assertEqual(response.status_code, 200, response.get_json())
        second = self.gemini.interactions.create.call_args_list[1].kwargs["input"]
        self.assertIn("CORREÇÃO", second)
        self.assertIn("[F1] a [F4]", second)

    def test_no_correction_when_the_request_is_already_long(self):
        with patch.object(ai_service, "CORRECTION_DEADLINE_SECONDS", -1.0):
            self.analyze("Contexto Canônico", gemini="Resposta fictícia sem nenhuma fonte.")
        self.assertEqual(self.gemini.interactions.create.call_count, 1)
        # Busca (4 x 15 s), Gemini e Groq antes; a correção pode levar o dobro do limite do Gemini.
        self.assertLess(ai_service.CORRECTION_DEADLINE_SECONDS + 2 * ai_service.GEMINI_TIMEOUT_SECONDS, 280)

    def test_better_answer_of_the_two_providers_is_used(self):
        only_classic = f"{CLASSIC} [F1]."
        both = f"{CLASSIC} [F1].\n\n{MODERN} [F3]."
        response = self.analyze("Contexto Canônico", gemini=only_classic, groq=both)
        self.assertEqual(response.get_json()["provider"], "groq")
        response = self.analyze("Contexto Canônico", gemini=only_classic, groq="Sem fonte.")
        payload = response.get_json()
        self.assertEqual((response.status_code, payload["provider"]), (200, "gemini"))
        self.assertIn("cita apenas fontes clássicas", payload["markdown"])

    def test_quota_failure_is_explained_and_logged_without_provider_text(self):
        error = RuntimeError("chave-secreta-ficticia https://provedor.example")
        error.status_code = 429
        response = self.analyze("Contexto Canônico", gemini=error, groq=error)
        self.assertEqual(response.status_code, 503)
        self.assertIn("limite de uso", response.get_json()["error"])
        self.assertIn("limite de uso", self.logs)
        self.assertNotIn("chave-secreta", self.logs + response.get_json()["error"])

    def test_only_missing_evidence_gets_the_note_about_sources(self):
        search = Mock()
        search.search.return_value = {"results": []}
        with (
            patch.object(ai_providers, "tavily_client", search),
            patch.object(ai_providers, "gemini_client", object()),
        ):
            response = self.client.post(
                "/api/analyze", headers={"X-CSRFToken": "token-ficticio"},
                json={"texto": "João 3:16", "tipo": "Contexto Canônico"},
            )
        self.assertEqual(response.status_code, 503)
        self.assertTrue(response.get_json()["evidence_missing"])


class AuditDetails(unittest.TestCase):
    def test_notice_counts_what_was_removed(self):
        text = render_research(audit_research(ANSWERS["introdução e conclusão sem fonte"], SOURCES))
        self.assertIn("2 parágrafos foram retirados", text)
        self.assertNotIn("### Síntese", text)
        self.assertNotIn("Conferência automática", render_research(
            audit_research(f"{CLASSIC} [F1].\n\n{MODERN} [F3].", SOURCES)
        ))

    def test_declared_gap_is_kept_and_labelled_but_claims_are_not(self):
        audit = audit_research(ANSWERS["lacuna declarada"], SOURCES)
        self.assertIn(f"{GAP_LABEL} Os trechos recuperados não informam", audit.body)
        for claim in (
            "Não há dúvida de que as fontes clássicas ensinam isso.",
            "Os trechos não informam a data. A cidade ficava no litoral.",
            "As fontes concordam plenamente sobre a autoria.",
        ):
            with self.subTest(claim=claim):
                self.assertNotIn(claim, audit_research(f"{CLASSIC} [F1].\n\n{claim}", SOURCES).body)

    def test_long_or_cut_answers_end_at_a_whole_paragraph(self):
        audit = audit_research(ANSWERS["resposta muito longa"], SOURCES)
        self.assertLess(len(audit.body), MAX_BODY_CHARS + 500)
        self.assertTrue(audit.body.endswith("[F2]"))
        self.assertIn("cortado por causa do tamanho", render_research(audit))
        cut = audit_research(f"{CLASSIC} [F1].\n\n{MODERN} [F3] e a frase fica pela met", SOURCES, truncated=True)
        self.assertNotIn("met", cut.body)

    def test_truncated_groq_answer_is_used_up_to_the_cut(self):
        client = Mock()
        client.chat.completions.create.return_value = SimpleNamespace(choices=[SimpleNamespace(
            finish_reason="length", message=SimpleNamespace(content=f"{CLASSIC} [F1].\n\n{MODERN} [F3].\n\nFrase pela met"),
        )])
        with (
            patch.object(ai_service, "retrieve_reformed_sources", return_value=SOURCES),
            patch.object(ai_providers, "gemini_client", None),
            patch.object(ai_providers, "groq_client", client),
        ):
            text, provider = ai_service.generate_research("Analise", "John 3")
        self.assertEqual(provider, "groq")
        self.assertIn(MODERN, text)
        self.assertNotIn("Frase pela met", text)

    def test_marker_spellings(self):
        for spelling, expected in {
            "[F1]": "[F1]", "[f1]": "[F1]", "(F1)": "[F1]", "[Fonte F1]": "[F1]", "[F1, F3]": "[F1] [F3]",
            "[F1; F3 e F4]": "[F1] [F3] [F4]", "[F1 F3]": "[F1] [F3]", "[F1–F3]": "[F1] [F2] [F3]",
            "[F1: Calvino]": "[F1]", "[F1, p. 3]": "[F1]", r"\[F1\]": "[F1]", "[^F1]": "[F1]",
            "[F<1>]": "[F1]", "(cf. F1 e F3)": "[F1] [F3]", "conforme F1": "conforme [F1]", "**[F1]**": "**[F1]**",
        }.items():
            with self.subTest(spelling=spelling):
                self.assertEqual(audit_research(f"{CLASSIC} {spelling}.", SOURCES).body, f"{CLASSIC} {expected}.")
        for spelling in ("[1]", "[F0]", "[F]", "[F12]", "[F1-F9]", "[F1, F8]", "[G1]", ""):
            with self.subTest(refused=spelling), self.assertRaises(ResearchRejected):
                audit_research(f"{CLASSIC} {spelling}.", SOURCES)

    def test_no_link_survives_in_any_spelling(self):
        for link in (
            "https://evil.example/a", "HTTP://EVIL.EXAMPLE", "www.evil.example", "evil.com/a", "Evil.Com",
            "<https://evil.example>", "[x](https://evil.example)", "[x](javascript:alert(1))", "![x](//evil.example/a.png)",
            "<a href='https://evil.example'>x</a>", "javascript:alert(1)", "data:text/html,x", "mailto:a@evil.com",
            "[x]: https://evil.example",
        ):
            with self.subTest(link=link):
                try:
                    body = audit_research(f"{CLASSIC} {link} [F1].\n\n{link}\n\n{MODERN} [F3].", SOURCES).body
                except ResearchRejected:
                    continue
                self.assertFalse(has_link(body), body)

    def test_garbage_never_breaks_the_check(self):
        for text in (None, "", "   ", 3, "[" * 5000, "(" * 5000, "|" * 3000, "[F1](" * 2000, "*_`" * 3000, "a.b" * 9000, "<a" * 9000):
            with self.subTest(text=str(text)[:10]):
                try:
                    audit_research(text, SOURCES)
                except ResearchRejected as exc:
                    self.assertTrue(str(exc))


class DiagnosticCommand(unittest.TestCase):
    def test_prints_status_only(self):
        from scripts import diagnostico

        error = RuntimeError("chave-secreta-ficticia")
        error.status_code = 429
        output = io.StringIO()
        with (
            patch.object(diagnostico, "retrieve_reformed_sources", return_value=SOURCES),
            patch.object(ai_providers, "gemini_client", object()),
            patch.object(ai_providers, "groq_client", object()),
            patch.object(ai_service, "_gemini_interaction", side_effect=error),
            patch.object(ai_providers, "_call_groq", return_value=ANSWERS["introdução e conclusão sem fonte"]),
            redirect_stdout(output),
        ):
            self.assertEqual(diagnostico.main(), 0)
        text = output.getvalue()
        self.assertIn("Bíblia no aplicativo: ok", text)
        self.assertIn("gemini: FALHA", text)
        self.assertIn("limite de uso", text)
        self.assertIn("sem_marcador=2", text)
        for hidden in ("chave-secreta", CLASSIC, "fictício", "https://"):
            self.assertNotIn(hidden, text)


if __name__ == "__main__":
    unittest.main()
