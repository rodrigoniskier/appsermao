"""Tópico em branco não sai no sermão final. Dados fictícios, sem rede."""
import copy
import io
import re
import unittest

from docx import Document

from exposibot import create_app
from exposibot.extensions import db
from exposibot.models import Sermon, User

FIELDS = ("titulo", "texto_base", "explicacao", "ilustracao", "aplicacao", "transicao")
BLANK = dict.fromkeys(FIELDS, "")
SPACES = dict.fromkeys(FIELDS, " \n\t\u00a0")
NULLS = dict.fromkeys(FIELDS)


def topic(**values):
    return {**BLANK, **values}


class BlankTopicsExportCase(unittest.TestCase):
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
        with self.client.session_transaction() as session:
            session["_user_id"] = str(self.user_id)
            session["_fresh"] = True

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()

    def sermon(self, topics):
        outline = {"ict": "Ideia fictícia", "conclusao": "Conclusão fictícia", "topicos": topics}
        with self.app.app_context():
            sermon = Sermon(user_id=self.user_id, research_notes=[], outline=copy.deepcopy(outline))
            db.session.add(sermon)
            db.session.commit()
            return sermon.id

    def outputs(self, sermon_id):
        """Texto e títulos numerados de cada saída do sermão."""
        document = Document(io.BytesIO(self.client.get(f"/sermon/{sermon_id}/download.docx").data))
        markdown = self.client.get(f"/sermon/{sermon_id}/download.md").text
        screen = self.client.get(f"/sermon/{sermon_id}/preview").text
        return {
            "docx": (
                "\n".join(p.text for p in document.paragraphs),
                [p.text.strip() for p in document.paragraphs if p.style.name == "Heading 2"],
            ),
            "md": (markdown, [t.strip() for t in re.findall(r"^### (.*)$", markdown, re.M)]),
            "preview": (screen, [t.strip() for t in re.findall(r"<h3>(.*?)</h3>", screen, re.S)]),
        }

    def assert_headings(self, topics, expected):
        outputs = self.outputs(self.sermon(topics))
        for name, (_, headings) in outputs.items():
            with self.subTest(output=name):
                self.assertEqual(headings, expected)
        return outputs

    def test_blank_topics_are_skipped_and_numbers_stay_in_sequence(self):
        self.assert_headings(
            [BLANK, topic(titulo="Primeiro"), SPACES, {}, topic(titulo="Segundo"), NULLS,
             topic(titulo="Terceiro"), BLANK],
            ["1. Primeiro", "2. Segundo", "3. Terceiro"],
        )

    def test_topic_with_any_single_field_is_kept(self):
        for field in FIELDS:
            with self.subTest(field=field):
                text = f"Conteúdo só em {field}"
                heading = f"2. {text}" if field == "titulo" else "2."
                outputs = self.assert_headings(
                    [topic(titulo="Primeiro"), BLANK, topic(**{field: text}), topic(titulo="Último")],
                    ["1. Primeiro", heading, "3. Último"],
                )
                for name, (body, _) in outputs.items():
                    self.assertIn(text, body, name)

    def test_all_topics_blank_leaves_no_number_and_keeps_the_rest(self):
        for topics in ([BLANK], [BLANK, SPACES, {}, NULLS], []):
            with self.subTest(topics=len(topics)):
                for name, (body, _) in self.assert_headings(topics, []).items():
                    self.assertNotIn("Elucidação", body, name)
                    self.assertNotIn("Aplicação:", body, name)
                    self.assertIn("Ideia fictícia", body, name)
                    self.assertIn("Conclusão fictícia", body, name)

    def test_exporting_does_not_touch_saved_topics_or_the_editor(self):
        topics = [topic(titulo="Primeiro"), BLANK, topic(titulo="Segundo")]
        sid = self.sermon(topics)
        self.outputs(sid)
        with self.app.app_context():
            self.assertEqual(db.session.get(Sermon, sid).outline["topicos"], topics)
        page = self.client.get(f"/sermon/{sid}").text
        initial = re.search(r'id="initial-outline" type="application/json">(.*?)</script>', page, re.S)
        self.assertEqual(self.app.json.loads(initial.group(1))["topicos"], topics)


if __name__ == "__main__":
    unittest.main()
