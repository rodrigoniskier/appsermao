"""Conferência das citações escritas pela IA. Casos vistos no site em 25/12/2026; sem rede e sem dados pessoais."""
import copy
import io
import json
import re
import unittest
from unittest.mock import patch

from docx import Document

from exposibot import ai_service, create_app
from exposibot.extensions import db
from exposibot.models import Sermon, User
from exposibot.research_audit import audit_research, render_research
from exposibot.routes_api import analysis_request
from exposibot.schemas import SermonOutline, strip_point_number
from exposibot.scripture_check import (
    Findings, authorities_without_source, check_text, original_words_without_source, review_outline,
)
from exposibot.security import render_markdown
from exposibot.source_policy import CLASSICAL, CONTEMPORARY, SourceResult

EXCERPT = "Trecho fictício com palavras suficientes para simular a busca. " * 10
SOURCES = [
    SourceResult(CLASSICAL, "CCEL — Calvin", "Commentary | John 3", "https://ccel.org/calvin/a.html", EXCERPT, 0.9, "a"),
    SourceResult(CONTEMPORARY, "Ligonier", "https://learn.ligonier.org/articles/c", "https://learn.ligonier.org/articles/c",
                 EXCERPT + " κόσμος", 0.9, "c"),
]
WRONG = "não confere com Isaías 45:22, que na Bíblia Livre diz: “Virai-vos a mim, e sede salvos"
POINT = {"titulo": "", "texto_base": "", "explicacao": "", "ilustracao": "", "aplicacao": "", "transicao": ""}


def check(text, bold=False):
    findings = Findings()
    return check_text(text, findings, bold=bold), findings


class QuotationCase(unittest.TestCase):
    def test_words_of_another_verse_are_marked_with_the_real_text(self):
        for text in (
            "Isaías 45:22 (“Buscai-me, e vivei”) [F1].",
            "(Isaías 45:22 “Buscai-me, e vivei”) [F1].",
            "“Buscai-me, e vivei” (Is 45.22) [F1].",
            "“Buscai-me, e vivei”, em Isaías 45:22 [F1].",
            "**Isaías 45:22**: “Buscai-me, e vivei” [F1].",
            "*“Buscai-me, e vivei”* (**Isaías 45:22**) [F1].",
            "Isaías\u00a045:22 diz: \"Buscai-me, e vivei\" [F1].",
            "Isaías 45:22 afirma que «Buscai-me, e vivei» [F1].",
            "Isaías 45:22: “Buscai-me, e vivei” [F1].",
            "“Buscai-me, e vivei” (cf. Is 45:22) [F1].",
            "“Buscai-me, e vivei” (ver **Isaías 45:22**) [F1].",
            "“Buscai-me, e vivei” (Is 45, 22) [F1].",
            "“Buscai-me, e vivei” (Is 45:22; Rm 8:28) [F1].",
        ):
            for bold in (False, True):
                with self.subTest(text=text, bold=bold):
                    marked, findings = check(text, bold)
                    self.assertIn(WRONG, marked)
                    self.assertEqual(findings.wrong, ["Isaías 45:22"])
                    self.assertIn("[F1]", marked)

    def test_same_words_with_their_own_reference_are_accepted(self):
        text = "“Buscai-me, e vivei” (Amós 5:4) [F1]."
        marked, findings = check(text)
        self.assertEqual((marked, findings.wrong), (text, []))
        exact = "“sede salvos, vós todos os limites da terra” (Isaías 45:22)."
        self.assertEqual(check(exact), (exact, Findings()))

    def test_quote_between_two_references_belongs_to_the_one_that_matches(self):
        text = "Isaías 45:22, “Buscai-me, e vivei” (Amós 5:4) [F1]."
        self.assertEqual(check(text)[0], text)

    def test_quote_of_another_reference_in_the_same_list_is_accepted(self):
        for text in ("“Buscai-me, e vivei” (Is 45:22; cf. Am 5:4) [F1].", "“Buscai-me, e vivei” (Is 45:22, Am 5:4 e Rm 8:28)."):
            with self.subTest(text=text):
                self.assertEqual(check(text)[0], text)

    def test_altered_quotes_seen_on_the_site_are_reported(self):
        for text, label in (
            ("“deu a sua vida pelos seus amigos” (cf. 1 Jo 3:16)", "1 João 3:16"),
            ("“discípulo a quem eu amo” (Jo 21, 24)", "João 21:24"),
            ("Rm 8.28: “Sabemos que Deus age em todas as coisas para o bem daqueles que o amam”.", "Romanos 8:28"),
        ):
            with self.subTest(text=text):
                self.assertEqual(check(text), (text, Findings(loose=[label])))

    def test_other_translations_are_not_marked_as_wrong(self):
        for text in (
            "“Porque Deus tanto amou o mundo que deu o seu Filho Unigênito” (João 3.16, NVI).",
            "Salmo 23:1 (“O Senhor é o meu pastor; de nada terei falta”).",
            "Rm 8.28: “Sabemos que Deus age em todas as coisas para o bem daqueles que o amam”.",
            "1 Co 13:4 (“O amor é paciente, o amor é bondoso”).",
        ):
            with self.subTest(text=text):
                marked, findings = check(text)
                self.assertEqual(marked, text)
                self.assertFalse(findings.wrong)

    def test_invented_ending_is_reported_for_comparison(self):
        text = "Deuteronômio 7:9 (“o Senhor, teu Deus, é fiel, ele te guardará para sempre”)."
        marked, findings = check(text)
        self.assertEqual(marked, text)
        self.assertEqual(findings.loose, ["Deuteronômio 7:9"])
        self.assertIn("compare antes de usar", " ".join(findings.notices()))

    def test_reference_that_does_not_exist_is_marked(self):
        marked, findings = check("Veja João 3:99 e Judas 2:1 e João 4:43-56 e João 25:1.")
        for reason in (
            "João 3 tem 36 versículos", "Judas tem 1 capítulo", "João 4 tem 54 versículos", "João tem 21 capítulos",
        ):
            self.assertIn(f"[referência não existe: {reason}]", marked)
        self.assertEqual(findings.marked, 4)

    def test_what_is_not_a_reference_stays_as_it_is(self):
        for text in (
            "", "os 12.5 por cento", "às 10.30 da manhã", "Capítulo 3:16 do livro", "na 3.2 e no item 4.5",
            "O termo “amor sacrificial do Pai” resume a ideia.", "Romanos 8, 9 e 10; Isaías 40, 55, 66 e João 3, 99", "Veja [F1] e João 3:16-18; 1 Coríntios 13:4–7; Sl 119.105.",
        ):
            with self.subTest(text=text):
                self.assertEqual(check(text), (text, Findings()))

    def test_greek_and_authorities_are_searched_only_in_the_excerpts(self):
        self.assertEqual(original_words_without_source("κόσμος e πᾶν", SOURCES), ["πᾶν"])
        self.assertEqual(authorities_without_source("Segundo Westminster e Calvino", SOURCES), ["Westminster"])
        self.assertEqual(authorities_without_source("eu vos digo", SOURCES), [])


class ResearchCase(unittest.TestCase):
    ANSWER = (
        "### Cânon\n\nIsaías 45:22 (“Buscai-me, e vivei”) amplia o convite [F1].\n\n"
        "A eleição universal em Cristo, segundo Westminster, aparece aqui [F1].\n\n"
        "O grego πᾶν τὸν κόσμον indica alcance [F2]."
    )

    def render(self):
        audit = audit_research(self.ANSWER, SOURCES)
        return audit, render_research(audit)

    def test_findings_are_visible_in_the_text_and_in_the_notices(self):
        audit, text = self.render()
        self.assertEqual(audit.kept, 3)
        self.assertIn(WRONG, text)
        self.assertIn("[não aparece nos trechos citados: Westminster]", text)
        self.assertIn("[grego ou hebraico não conferido]", text)
        self.assertIn("1 citação bíblica não confere", text)
        self.assertIn("confira na obra: Westminster", text)
        self.assertNotIn("Buscai", audit.summary())

    def test_source_titles_have_no_stray_symbols(self):
        _, text = self.render()
        self.assertIn("Commentary | John 3", text)
        self.assertIn("Página sem título em learn.ligonier.org", text)
        self.assertNotIn("link omitido", text)
        self.assertNotIn("\\|", render_markdown("Fonte antiga \\| CCEL"))

    def test_prompt_brings_the_real_passage_and_forbids_quoting_by_heart(self):
        request = "\n".join(str(part) for part in analysis_request("João 3:16", "Contexto Canônico"))
        self.assertIn("Porque Deus amou o mundo de tal maneira", request)
        self.assertNotIn("TEXTO DA PASSAGEM", "\n".join(str(p) for p in analysis_request("um tema", "Contexto Canônico")))
        long = "\n".join(str(part) for part in analysis_request("Salmos 119", "Contexto Canônico"))
        self.assertIn("(continua)", long)
        self.assertIn("escreva só a referência, sem aspas", ai_service.RESEARCH_AUDIT_RULE)


class OutlineCase(unittest.TestCase):
    def outline(self, **values):
        return SermonOutline.model_validate(values).model_dump()

    def test_numbers_leave_the_titles_and_only_the_numbers(self):
        for title, expected in {
            "1. O Amor de Deus": "O Amor de Deus", "2) A fé": "A fé", "3 - A vida": "A vida", "1 . Graça": "Graça",
            "40 dias no deserto": "40 dias no deserto", "1ª lição": "1ª lição", "3:16 em foco": "3:16 em foco",
            "2.000 porcos": "2.000 porcos", "": "", "7": "7",
        }.items():
            with self.subTest(title=title):
                self.assertEqual(strip_point_number(title), expected)
        for title in ("Ponto 1: O Amor", "II. O Amor", "Tópico 2 – O Amor", "1. O Amor"):
            with self.subTest(title=title):
                reviewed, _ = review_outline(self.outline(topicos=[{**POINT, "titulo": title}]), "João 3:16")
                self.assertEqual(reviewed["topicos"][0]["titulo"], "O Amor")

    def test_fcd_that_repeats_the_verse_is_left_blank_with_a_notice(self):
        verse = "Deus amou o mundo de tal maneira que deu o seu Filho unigênito, para que todo o que nele crê não pereça."
        reviewed, notices = review_outline(self.outline(fcd=verse), "João 3:16")
        self.assertEqual(reviewed["fcd"], "")
        self.assertIn("FCD ficou em branco", " ".join(notices))
        human = "O ser humano confia em si mesmo, teme a condenação e resiste a crer no Filho que o Pai deu."
        for reference in ("João 3:16", "tema livre"):
            reviewed, notices = review_outline(self.outline(fcd=human), reference)
            self.assertEqual((reviewed["fcd"], notices), (human, []))

    def test_marks_never_make_the_outline_too_long_to_save(self):
        text = "Isaías 45:22 (“Buscai-me, e vivei”). "
        text += "a" * (4000 - len(text))
        original = self.outline(fcd=text)
        reviewed, notices = review_outline(original, "João 3:16")
        SermonOutline.model_validate(reviewed)
        self.assertEqual(reviewed["fcd"], text)
        self.assertIn("confira todas", " ".join(notices))


class WholeSermonCase(unittest.TestCase):
    """O conteúdo dos arquivos, do primeiro campo ao último."""

    OUTLINE = {
        "ict": "Ideia central fictícia", "tese": "Tese fictícia", "fcd": "Condição fictícia",
        "proposito_especifico": "Propósito fictício", "intro": "Introdução fictícia",
        "topicos": [
            {"titulo": "1. O Amor de Deus", "texto_base": "João 3:16a", "explicacao": "Explicação um",
             "ilustracao": "Ilustração um", "aplicacao": "Aplicação um", "transicao": "Transição um"},
            POINT,
            {"titulo": "3. A vida eterna", "texto_base": "João 3:16b", "explicacao": "Explicação dois",
             "ilustracao": "Ilustração dois", "aplicacao": "Aplicação dois", "transicao": "Transição dois"},
        ],
        "conexao_cristocentrica": "Conexão fictícia", "conclusao": "Conclusão fictícia",
    }

    def setUp(self):
        self.app = create_app({
            "TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:", "RATELIMIT_ENABLED": False,
        })
        note = render_research(audit_research(ResearchCase.ANSWER, SOURCES))
        with self.app.app_context():
            db.create_all()
            user = User(name="Pessoa fictícia", email="ficticia@example.org")
            user.set_password("senha-ficticia-1")
            db.session.add(user)
            db.session.flush()
            sermon = Sermon(
                user_id=user.id, title="Sermão fictício", reference="João 3:16", outline=copy.deepcopy(self.OUTLINE),
                research_notes=[{"tipo": "Contexto Canônico", "markdown": note}],
            )
            db.session.add(sermon)
            db.session.commit()
            self.sermon_id, user_id = sermon.id, user.id
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session.update({"_user_id": str(user_id), "_fresh": True, "_csrf_token": "t"})

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()

    def word(self, path):
        response = self.client.get(f"/sermon/{self.sermon_id}/{path}")
        self.assertEqual(response.status_code, 200)
        return [p.text for p in Document(io.BytesIO(response.data)).paragraphs if p.text.strip()]

    def test_word_and_markdown_hold_every_field_in_order(self):
        expected = ["Ideia central fictícia", "Tese fictícia", "Introdução fictícia"]
        for number, (title, word) in enumerate((("O Amor de Deus", "um"), ("A vida eterna", "dois")), 1):
            expected += [f"{number}. {title}", *(f"{label} {word}" for label in ("Explicação", "Ilustração", "Aplicação", "Transição"))]
        expected += ["Conexão fictícia", "Conclusão fictícia"]
        files = {
            "docx": "\n".join(self.word("download.docx")),
            "md": self.client.get(f"/sermon/{self.sermon_id}/download.md").text,
            "preview": self.client.get(f"/sermon/{self.sermon_id}/preview").text,
        }
        for name, content in files.items():
            position = 0
            for piece in expected:
                with self.subTest(output=name, piece=piece):
                    found = content.find(piece, position)
                    self.assertGreaterEqual(found, 0)
                    position = found
            with self.subTest(output=name):
                self.assertNotRegex(content, r"\d\. \d\. ")

    def test_research_file_keeps_the_marks_without_stray_symbols(self):
        content = "\n".join(self.word("research.docx"))
        self.assertIn(WRONG, content)
        self.assertIn("[não aparece nos trechos citados: Westminster]", content)
        self.assertIn("Commentary | John 3", content)
        self.assertNotRegex(content, r"\*\*|\\\|")

    def test_editor_keeps_the_saved_title(self):
        self.assertIn("1. O Amor de Deus", self.client.get(f"/sermon/{self.sermon_id}").text)

    def test_suggestion_arrives_checked_with_the_notices(self):
        answer = json.dumps({
            "ict": "Isaías 45:22 (“Buscai-me, e vivei”).", "topicos": [{**POINT, "titulo": "1. O Amor"}],
        })
        with patch.object(ai_service, "generate_sermon_json", return_value=(answer, "gemini")):
            response = self.client.post(
                "/api/suggest_sermon", json={"notes": "Notas fictícias", "reference": "João 3:16"},
                headers={"X-CSRFToken": "t", "X-CSRF-Token": "t"},
            )
        self.assertEqual(response.status_code, 200, response.text)
        data = response.get_json()
        self.assertIn(WRONG, data["ict"])
        self.assertEqual(data["topicos"][0]["titulo"], "O Amor")
        self.assertTrue(re.search(r"1 citação bíblica não confere", " ".join(data["_avisos"])))


if __name__ == "__main__":
    unittest.main()
