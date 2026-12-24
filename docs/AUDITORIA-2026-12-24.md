# ExposiBot — auditoria técnica de 24/12/2026

**Escopo:** repositório `rodrigoniskier/appsermao`, base `699183afb2cefc071cd32b21f9e703bc37070e91`.
Revisão de código, segurança, fontes, geração, API, interface e implantação, com testes isolados.
Nenhuma alteração foi feita na instância publicada, nas contas, nas chaves, nos sermões ou no banco de produção.

## Achados corrigidos

| Achado da versão anterior | Correção desta rodada |
|---|---|
| Gemini podia buscar livremente; fallback podia responder sem resultados Tavily. A política original incluía sites amplos sem conferir a URL real. | Consulta delimitada a categorias clássica/confessional e contemporânea/institucional curadas, com validação local de domínio, caminho, tipo de URL, score, título, trecho e deduplicação. Sem corpus das duas categorias, resposta de indisponibilidade sem análise artificial. |
| URLs, autores e referências podiam ser fornecidos pelo modelo, sem relação verificável com a recuperação. | Um único corpus de evidências identificado com [F1], [F2] etc.; Gemini e Groq usam esse corpus sem ferramentas de busca. Marcadores inválidos, links gerados, bibliografia não autorizada, ausência de categoria ou parágrafo sem marcador provocam rejeição/fallback. A bibliografia é anexada pelo servidor a partir dos links aceitos. |
| Respostas ou saídas JSON truncadas/inválidas podiam seguir o fluxo; chamadas podiam falhar em configuração ou retornar sem estrutura útil. | Validação de Markdown estrutural, JSON/Pydantic e conteúdo mínimo, tratamento de falhas e fallback controlado, limites de tempo/tokens, sem registro de valores de credenciais. |
| CSRF com caracteres inesperados podia gerar erro, sessão expirada podia devolver HTML a AJAX, e erros de payload não eram sempre tratáveis. | Validação segura dos tokens, respostas JSON coerentes e códigos HTTP, autenticação e autorização por objeto, limites de tamanhos/tipos/caracteres e cache privado. |
| Concorrência do autosave, alteração de referência durante pesquisa e resposta tardia podiam causar perda ou incorporação de material obsoleto. | Requisições de gravação serial, revisão via `updated_at` e CAS atômico, aviso de conflito 409 e recuperação local explícita, retry manual, cancelamento de resultado obsoleto, prévia/exports aguardam salvamento. Cache bíblico não muda revisão do sermão. |
| Validação incompleta de referências, intervalos e respostas de Bíblia; cache e dados exportados exigiam proteção. | Validação de limites e formato, timeout e bloqueio de redirect do provedor bíblico, sanitização de Markdown e links no servidor e DOM, tratamento de controles XML proibidos, compatibilidade com documentos e notas legadas. |
| Pesquisa e sermão não deixavam suficientemente explícita a responsabilidade de auditoria. | Avisos visíveis no workspace, nos resultados, no esboço, na visualização/revisão e nas exportações DOCX/Markdown. Links/identificadores são instrumentos de conferência, não certificado de fidelidade. |
| Testes podiam carregar configuração de produção. Backup por cópia direta do arquivo SQLite não garantia incluir transações confirmadas em WAL. | App factory de testes isolado; script executa testes e migração sintética antes da real. Snapshot SQLite da configuração efetiva com API de backup, verificação de integridade e permissão restrita. Atualização aborta se DB esperado estiver ausente; banco externo exige backup previamente confirmado. |
| Cadastro público e limites apenas por IP podiam facilitar uso indevido das APIs. | Opção de fechar novos cadastros sem impedir contas existentes, limites por conta adicionados aos limites por IP; sem presumir limite de gastos. Padrão de cadastro preservado; nenhuma alteração de configuração de produção. |
| Indicador de prontidão verificava somente a conexão. | Readiness verifica tabelas e campos de uso real; script confirma schema após migração. |

## Política de fontes

O registro de fontes é mantido em `exposibot/source_policy.py`: autores clássicos da Christian
Classics Ethereal Library (Calvino, Owen, Edwards, Hodge, Matthew Henry e continuadores, Watson, Kuyper e Bavinck em caminhos de obra específicos),
textos históricos/confessionais de Westminster publicados pela Orthodox Presbyterian Church
e Igreja Presbiteriana do Brasil; artigos e recursos de instituições reformadas contemporâneas
Ligonier (inclusive português), Reformed Forum, RTS, OPC e Westminster Theological Seminary.
Não se admite uma fonte apenas porque o endereço contém uma palavra religiosa ou reformada.
Cada categoria recebe uma busca inicial e, somente se precisar, uma segunda restrita aos domínios
permitidos; a mesma validação local permanece obrigatória. No máximo quatro buscas básicas por
solicitação; a tentativa de modelo alternativo reutiliza a mesma evidência.

Fontes de identidade/curadoria: ver registro no código, por exemplo
[OPC — confissões](https://opc.org/confessions.html), [CCEL — Calvino](https://www.ccel.org/c/calvin/index.html),
[Ligonier — teologia reformada](https://learn.ligonier.org/guides/reformed-theology),
[Reformed Forum](https://reformedforum.org/about/) e [RTS — crenças](https://rts.edu/about/beliefs).
[Documentação Tavily sobre pesquisa e filtros](https://docs.tavily.com/documentation/best-practices/best-practices-search).
O [allowlist PythonAnywhere](https://www.pythonanywhere.com/whitelist/) consultado nesta data inclui
api.tavily.com, api.groq.com e .googleapis.com. A inclusão **não** verifica a conexão do seu processo/conta.

**Precisão da garantia:** a política valida a procedência e os marcadores estruturais da análise,
com trechos recuperados pelo buscador. Não valida semântica, autoria de cada artigo, leitura integral,
relevância exegética, licença editorial ou afirmações teológicas de cada parágrafo. Não é auditoria
humana de cada fonte e não garante que toda pergunta terá fontes suficientes ou que um modelo estará
disponível. Se uma categoria faltar, a falha explícita indica limitação da consulta, não inexistência
de literatura. Não há alegação de acesso a edições licenciadas ou aparatos BHS/UBS5.

O pregador/pesquisador deve conferir texto e contexto bíblicos, referências, edição,
terminologia, autoria, coerência confessional, aplicações e ilustrações. Notas manuais são
preservadas como documentos do autor, não promovidas a fontes automaticamente validadas.

## Implantação

O código está preparado para o procedimento no [guia de atualização](../DEPLOY_PYTHONANYWHERE.md).
Não há migração nova ou destrutiva. A configuração real e o banco precisam permanecer preservados.
Não é necessário contratar um serviço novo para esta atualização; o uso das APIs depende da conta,
dos limites e do plano existentes. A pesquisa automática requer Tavily e ao menos um modelo.
Nenhuma chave real, pesquisa paga, pedido de aumento de cota ou Reload foi executado.

## Evidência de validação

- Baseline antes das correções: 21 testes aprovados.
- Depois das correções: **61 testes unitários e de integração aprovados** em Python 3.12.16
  (40 testes adicionais; inclui 24 de orquestração/filtragem de fontes, testes de backend, de migração
  e do fluxo autenticado de pesquisa com respostas sintéticas).
- `ruff check app.py exposibot tests migrations scripts`, `git diff --check`,
  `node --check static/js/workspace.js`, compilação Python e `bash -n`: aprovados.
- `pip check`: aprovado. `pip-audit --local` sobre o ambiente instalado: nenhuma
  vulnerabilidade conhecida reportada na base consultada em 24/12/2026 (não é garantia de ausência).
  Versões do SDK instaladas/testadas: Tavily 0.8.5, Google GenAI 2.34.0, Groq 0.37.1.
- Teste integrado real no Chromium, com Flask/SQLite local e respostas externas simuladas:
  fluxo de login/cadastro, PATCH serial, recuperação de falha, duas abas (409), links/HTML inseguros,
  incorporação única, resposta obsoleta, prévia, viewport desktop/três colunas e 390px/teclado: aprovado.
- Script de deploy `--check-only --skip-install`: aprovado. Migração sintética
  `20260908_01 (head)`, login, health e readiness aprovados.
- Script completo executado **somente contra um banco sintético local existente**:
  snapshot SQLite consistente e íntegro, permissão 0600, migração e conferência de esquema,
  dados de nota/esboço preservados no original e na cópia. Nenhum reload real.
- Não testado: consulta Tavily ou geração Gemini/Groq com chaves/cotas reais; funcionamento da
  API bíblica externa; corpus e aderência teológica reais; ambiente PythonAnywhere após Git pull.
  Após o Reload, ensaie uma única pesquisa e abra as referências originais das duas categorias.

A suíte pode ser repetida por `python -m unittest discover -s tests -v` no virtualenv.
O teste opcional de navegador é `tests/workspace_browser_check.py` e requer Playwright e
Chromium, não sendo requisito para o deploy. Os testes de rede simulam retornos do provedor.
