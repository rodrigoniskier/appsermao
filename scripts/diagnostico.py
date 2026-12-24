"""Diagnóstico das análises no próprio servidor, para quando a tela mostra erro.

    python -m scripts.diagnostico

Faz uma busca e um pedido a cada IA configurada (gasta uma análise da cota gratuita de cada uma).
Mostra só situação, tempo e motivo: nenhuma chave, nenhum texto de sermão, nenhuma resposta da IA.
"""

import time

import exposibot

exposibot._load_environment()  # os provedores leem as chaves do .env ao serem importados

from exposibot import ai_providers, ai_service, bible  # noqa: E402
from exposibot.research_audit import ResearchRejected, audit_research  # noqa: E402
from exposibot.routes_api import analysis_request  # noqa: E402
from exposibot.source_policy import InsufficientSources, NoEvidenceFound, retrieve_reformed_sources  # noqa: E402

REFERENCE, LENS = "João 3:16", "Contexto Canônico"


def _timed(call):
    started = time.monotonic()
    try:
        return call(), None, time.monotonic() - started
    except Exception as exc:
        return None, exc, time.monotonic() - started


def main():
    print("Bíblia no aplicativo:", "ok" if bible.fetch_passage(REFERENCE) else "FALHA: arquivos ausentes")
    for name, present in ai_providers.available_providers().items():
        print(f"Chave {name}:", "configurada" if present else "ausente")

    prompt, query = analysis_request(REFERENCE, LENS)
    sources, error, seconds = _timed(lambda: retrieve_reformed_sources(ai_providers.tavily_client, query))
    if error:
        cause = "sem trechos suficientes" if isinstance(error, NoEvidenceFound) else ai_providers.failure_reason(
            error.__cause__ if isinstance(error, InsufficientSources) and error.__cause__ else error
        )
        print(f"Busca de fontes: FALHA em {seconds:.0f}s: {cause}")
        return 1
    print(f"Busca de fontes: ok em {seconds:.0f}s, {len(sources)} trechos")

    ask = ai_service.research_asker(prompt, query, sources)
    worked = False
    for provider, client in (("gemini", ai_providers.gemini_client), ("groq", ai_providers.groq_client)):
        if not client:
            continue
        answer, error, seconds = _timed(lambda provider=provider: ask(provider))
        if isinstance(error, ai_providers.TruncatedAnswer) and error.text:
            answer, error = error.text, None
        if error:
            print(f"{provider}: FALHA em {seconds:.0f}s: {ai_providers.failure_reason(error)}")
            continue
        try:
            print(f"{provider}: resposta em {seconds:.0f}s, {audit_research(answer, sources).summary()}")
            worked = True
        except ResearchRejected as exc:
            print(f"{provider}: resposta em {seconds:.0f}s, RECUSADA: {exc.code}")
    return 0 if worked else 1


if __name__ == "__main__":
    raise SystemExit(main())
