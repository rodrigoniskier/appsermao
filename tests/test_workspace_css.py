from pathlib import Path
import unittest


class WorkspaceCssTestCase(unittest.TestCase):
    def test_workspace_uses_app_root_instead_of_locking_body(self):
        css = Path("static/css/workspace.css").read_text(encoding="utf-8")

        body_block = css.split("#workspace-app", 1)[0]
        self.assertNotIn("overflow: hidden", body_block)
        self.assertIn("overflow-y: auto", body_block)

        self.assertIn("#workspace-app", css)
        self.assertIn("display: flex", css)
        self.assertIn("height: calc(100dvh - 54px)", css)
        self.assertIn("#tab-outline.active { display: block; }", css)


class WorkspaceStaticContractTestCase(unittest.TestCase):
    """Fast source-level guards. Actual UI behaviour is checked in the optional browser smoke test."""

    def test_audit_notice_and_safe_export_controls_are_present(self):
        workspace = Path("templates/workspace.html").read_text(encoding="utf-8")
        preview = Path("templates/sermon_preview.html").read_text(encoding="utf-8")
        self.assertIn('Pesquisa assistida por IA — não validada.', workspace)
        self.assertIn('revisão humana obrigatória', workspace)
        self.assertIn('Evidências insuficientes não significam inexistência de fontes.', workspace)
        self.assertIn('não validado por revisão humana', preview)
        self.assertIn('data-updated-at=', workspace)
        self.assertIn('dashboard.download_research_docx', workspace)
        self.assertIn('data-save-before-nav', workspace)
        self.assertIn('aria-selected="true"', workspace)

    def test_registration_links_respect_setting(self):
        for name in ("base.html", "login.html"):
            template = Path("templates", name).read_text(encoding="utf-8")
            self.assertIn('config.get("ALLOW_REGISTRATION", true)', template)

    def test_markdown_rendering_has_inert_parser_and_safe_link_filter(self):
        js = Path("static/js/workspace.js").read_text(encoding="utf-8")
        self.assertNotIn("$('ai-output').innerHTML", js)
        self.assertNotIn("body.innerHTML", js)
        self.assertIn("document.createElement('template')", js)
        self.assertIn("safeHref(node.getAttribute('href'))", js)
        self.assertIn("response.status === 409", js)


if __name__ == "__main__":
    unittest.main()
