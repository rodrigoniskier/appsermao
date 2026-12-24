"""Optional real-Chromium regression test; synthetic credentials and mocked AI only.

From repo root, install Playwright and run:
EXPOSIBOT_TEST_CHROMIUM=/path/to/chromium python tests/workspace_browser_check.py
"""
import json
import os
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server

from exposibot import create_app
from exposibot.extensions import db


def run():
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app({
            "TESTING": True,
            "SECRET_KEY": "synthetic-test-secret-not-for-production",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///" + str(Path(tmp) / "ui.sqlite"),
            "RATELIMIT_ENABLED": False,
            "ALLOW_REGISTRATION": True,
            "SESSION_COOKIE_SECURE": False,
        })
        with app.app_context():
            db.create_all()
        http = make_server("127.0.0.1", 0, app, threaded=True)
        port = http.server_port
        worker = threading.Thread(target=http.serve_forever, daemon=True)
        worker.start()
        origin = f"http://127.0.0.1:{port}"
        try:
            with sync_playwright() as pw:
                options = {"args": ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]}
                chromium = os.getenv("EXPOSIBOT_TEST_CHROMIUM")
                if chromium:
                    options["executable_path"] = chromium
                browser = pw.chromium.launch(**options)
                context = browser.new_context(accept_downloads=True, viewport={"width": 1366, "height": 900})
                # No external services are called; test fixtures simulate their endpoints.
                context.route("**/api/bible/catalog", lambda route: route.fulfill(json={"books": [], "version": "TEST"}))
                context.route("**/api/passage?*", lambda route: route.fulfill(json={"version": "TEST", "text": "Texto bíblico fictício para teste."}))
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("dialog", lambda dialog: dialog.accept())
                page.goto(origin + "/register")
                page.locator("#register-name").fill("Usuário fictício")
                page.locator("#register-email").fill("ui-test@example.org")
                page.locator("#register-password").fill("SyntheticPassword2026")
                page.locator('button[type="submit"]').click()
                expect(page.get_by_role("heading",name="Meus Sermões")).to_be_visible()
                page.get_by_role("button", name="+ Novo Sermão").click()
                expect(page.locator("#workspace-app")).to_be_visible()
                workspace_url = page.url
                expect(page.get_by_text("Pesquisa assistida por IA — não validada.")).to_be_visible()
                assert page.locator(".workspace-header").bounding_box()["height"] == 54
                assert page.locator("#tab-research").evaluate("(node) => getComputedStyle(node).gridTemplateColumns.split(' ').length") == 3

                # Delay first PATCH; while in flight make another edit. The second
                # request must wait, then carry new content and the acknowledged token.
                held = []
                def hold_patch(route):
                    held.append(route)
                page.route("**/api/sermons/*", hold_patch)
                page.locator("#bible-ref").fill("João 3:16")
                page.wait_for_timeout(1100)
                assert len(held) == 1, len(held)
                first_payload = held[0].request.post_data_json
                assert first_payload["expected_updated_at"]
                page.get_by_role("tab", name="2. Esboço").click()
                page.locator("#ict").fill("Edição realizada durante a primeira gravação")
                page.wait_for_timeout(1100)
                assert len(held) == 1, "overlapping PATCH"
                with page.expect_response(lambda response: "/api/sermons/" in response.url and response.request.method == "PATCH") as response:
                    held[0].continue_()
                first_version = response.value.json()["updated_at"]
                page.wait_for_timeout(300)
                assert len(held) == 2, len(held)
                second_payload = held[1].request.post_data_json
                assert second_payload["expected_updated_at"] == first_version
                assert second_payload["outline"]["ict"] == "Edição realizada durante a primeira gravação"
                held[1].continue_()
                expect(page.locator("#autosave-indicator")).to_contain_text("Salvo às")
                page.unroute("**/api/sermons/*", hold_patch)

                # Error recovery path leaves text intact and explicitly retries.
                page.route("**/api/sermons/*", lambda route: route.fulfill(status=503, json={"error": "Falha simulada"}))
                page.locator("#tese").fill("Edição preservada após erro")
                expect(page.locator("#autosave-indicator")).to_have_text("Falha simulada")
                expect(page.locator("#retry-save")).to_be_visible()
                expect(page.locator("#recover-draft")).to_be_visible()
                page.unroute("**/api/sermons/*")
                page.locator("#retry-save").click()
                expect(page.locator("#autosave-indicator")).to_contain_text("Salvo às")

                page.get_by_role("tab", name="1. Pesquisa").click()
                # Even a malicious result accidentally emitted by the API cannot
                # inject executable nodes, attributes, or JS URLs in the active DOM.
                success = {
                    "html": '<p onclick="window.__bad=1">Análise fictícia <a href="javascript:alert(1)">inseguro</a> <a href="https://example.org/a">fonte</a><img src="x" onerror="window.__bad=2"><script>window.__bad=3</script></p>',
                    "markdown": "Análise fictícia em parágrafo. Referências consultadas: https://example.org/a",
                }
                page.route("**/api/analyze", lambda route: route.fulfill(json=success))
                page.get_by_role("button", name="🔗 Canônico").click()
                expect(page.locator("#ai-output")).to_contain_text("Análise fictícia")
                assert page.locator("#ai-output script, #ai-output img, #ai-output [onclick], #ai-output [onerror]").count() == 0
                assert page.locator("#ai-output a").first.get_attribute("href") is None
                assert page.locator("#ai-output a").last.get_attribute("href") == "https://example.org/a"
                assert page.evaluate("window.__bad === undefined")
                page.locator("#incorporate-note").click()
                expect(page.locator("#staged-content .note-item")).to_have_count(1)
                expect(page.locator("#incorporate-note")).to_be_disabled()
                expect(page.locator("#staged-content .note-body")).to_contain_text("Referência analisada: João 3:16")
                page.unroute("**/api/analyze")
                # A different request fails. Prior success cannot be incorporated.
                page.route("**/api/analyze", lambda route: route.fulfill(status=503, json={"error":"Evidências insuficientes"}))
                page.get_by_role("button", name="📜 Histórico").click()
                expect(page.locator("#ai-output")).to_contain_text("não significa que não existam fontes")
                expect(page.locator("#incorporate-note")).to_be_disabled()
                page.unroute("**/api/analyze")

                # Late analysis associated with another passage must be ignored.
                delayed = []
                page.route("**/api/analyze", lambda route: delayed.append(route))
                page.get_by_role("button", name="🔗 Canônico").click()
                page.wait_for_timeout(250)
                assert len(delayed)==1
                page.locator("#bible-ref").fill("Romanos 8:1")
                expect(page.locator("#incorporate-note")).to_be_disabled()
                try:
                    delayed[0].fulfill(json=success)
                except Exception:
                    pass  # browser cancelled the stale fetch
                expect(page.locator("#ai-output")).to_contain_text("Referência alterada.")
                page.unroute("**/api/analyze")

                # A suggestion returned after an edit never overwrites the edit.
                suggestion = []
                page.route("**/api/suggest_sermon", lambda route: suggestion.append(route))
                page.get_by_role("tab",name="2. Esboço").click()
                expect(page.get_by_text("Rascunho assistido por IA — revisão humana obrigatória.")).to_be_visible()
                page.locator("#suggest-sermon").click()
                page.wait_for_timeout(250)
                assert len(suggestion)==1
                page.locator("#ict").fill("Nova edição enquanto a IA trabalha")
                suggestion[0].fulfill(json={"ict":"NÃO sobrescrever","topicos":[{"titulo":"Fictício"}]})
                expect(page.locator("#suggest-status")).to_contain_text("não foi aplicada")
                expect(page.locator("#ict")).to_have_value("Nova edição enquanto a IA trabalha")
                page.unroute("**/api/suggest_sermon")
                expect(page.locator("#autosave-indicator")).to_contain_text("Salvo às")

                # Preview opens with last change, without waiting for debounce.
                page.locator("#tese").fill("Tese instantânea antes da prévia")
                with context.expect_page() as preview_info:
                    page.get_by_role("link", name="Preview / Baixar").click()
                preview = preview_info.value
                preview.wait_for_url("**/preview")
                expect(preview.get_by_text("Tese instantânea antes da prévia")).to_be_visible()
                expect(preview.get_by_text("Rascunho assistido por IA — não validado por revisão humana.")).to_be_visible()
                preview.close()

                # Cross-tab optimistic version: an older editor cannot silently
                # overwrite another tab's saved draft; it can download local changes.
                other = context.new_page()
                other.goto(workspace_url)
                other.get_by_role("tab",name="2. Esboço").click()
                other.locator("#ict").fill("Alteração gravada pela segunda aba")
                expect(other.locator("#autosave-indicator")).to_contain_text("Salvo às")
                page.locator("#ict").fill("Rascunho concorrente da primeira aba")
                expect(page.locator("#autosave-indicator")).to_contain_text("Conflito")
                expect(page.locator("#recover-draft")).to_be_visible()
                with page.expect_download() as download_info:
                    page.locator("#recover-draft").click()
                draft = json.loads(Path(download_info.value.path()).read_text(encoding="utf-8"))
                assert draft["outline"]["ict"] == "Rascunho concorrente da primeira aba"
                other.reload()
                other.get_by_role("tab",name="2. Esboço").click()
                expect(other.locator("#ict")).to_have_value("Alteração gravada pela segunda aba")

                # Responsive stacking; keyboard tabs and focus labels.
                other.set_viewport_size({"width":390,"height":844})
                other.locator("#outline-tab").focus()
                other.keyboard.press("ArrowLeft")
                expect(other.locator("#research-tab")).to_have_attribute("aria-selected","true")
                assert other.locator("#tab-research").evaluate("(node) => getComputedStyle(node).flexDirection") == "column"
                assert other.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
                assert not errors, errors
                context.close()
                browser.close()
                print("PASS: Chromium real, PATCH serial/CAS, recuperação de falha, fontes inseguras neutralizadas, incorporação única, análise e sugestão obsoletas rejeitadas, prévia atualizada, conflito entre abas e mobile/teclado.")
        finally:
            http.shutdown()
            worker.join(timeout=5)


if __name__ == "__main__":
    run()
