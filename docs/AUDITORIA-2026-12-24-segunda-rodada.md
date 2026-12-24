# ExposiBot — segunda auditoria de 24/12/2026

**Base:** `f634ab8` (PR #19, juntado no mesmo dia). Esta rodada releu o código inteiro, reproduziu
cada erro antes de corrigir e deixou um teste para cada um. Dados fictícios; nenhum serviço real,
chave, sermão ou banco de produção foi usado.

## Corrigido

| Gravidade | O que acontecia | Correção |
|---|---|---|
| Alta | O limite de saída do Gemini (4096, novo no PR #19) inclui o raciocínio do modelo. Análises e esboços podiam voltar incompletos e virar erro. | Limite de 16384, raciocínio baixo e uma só repetição em falha do provedor. |
| Alta | Análises corretas eram descartadas quando a IA escrevia `[F1] (cf. v. 3)`, `[F1, F2]`, um título em negrito ou uma linha divisória. | Só a forma é ajustada. Fonte inventada, link e parágrafo sem fonte continuam recusados. |
| Alta | Sermões da primeira versão usam "Consolação", "Ético/Moral" e "Consagração". A tela não reconhecia e o salvamento automático apagava o propósito. | Convertidos para "Pastoral/Consolador", "Ético" e "Missionário/Consagratório". |
| Alta | Referência antiga com mais de 255 caracteres, ou um caractere invisível colado de PDF/Word, impedia salvar o sermão inteiro. | Referência já gravada é aceita; caracteres invisíveis são limpos ao salvar. |
| Média | Digitando sem pausa, nada era salvo; com conexão lenta, saía um pedido por tecla até bater no limite. Falha de rede não era repetida. | Salva no máximo a cada 5 s e repete falhas passageiras sozinho. |
| Média | Depois de a sessão expirar, a aba aberta nunca mais conseguia salvar. | Basta entrar de novo em outra aba e clicar em "Tentar salvar". |
| Média | No PythonAnywhere o limite de tentativas de login contava todos os visitantes juntos: dez erros de um bloqueavam todos por um minuto. | Conta por visitante (`X-Real-IP`, aceito só naquele ambiente). |
| Média | "João 3.16", "1 Co 13", "Êx 20" e "1ª Coríntios" não eram reconhecidos. | Formatos brasileiros aceitos, com ponto, vírgula ou dois-pontos. |
| Média | No Word, links com `_` saíam quebrados e apareciam `&amp;` e barras no texto. | Links e caracteres saem inteiros. |
| Média | Sermão com campo vazio no banco (NULL) dava erro ao abrir. | Abre normalmente. |
| Média | O pedido de pesquisa ao Groq ficava no limite da cota gratuita por minuto. | Trechos menores, com todas as fontes mantidas. |
| Baixa | Data 3 horas adiantada, situação em inglês ("research"), "esboço" sem conteúdo, quebras de linha perdidas na ICT, na tese e na prévia, texto bíblico buscado de novo sem necessidade, foco do teclado pouco visível. | Corrigidos. |

## Conferido e sem problema

Dono do sermão checado em todas as rotas; CSRF; HTML da IA limpo no servidor e no navegador; consultas
ao banco parametrizadas; nenhuma chave no código nem no histórico do Git; `.env`, banco e cópias fora
do Git; nenhuma falha conhecida nas bibliotecas (`pip-audit`, 24/12/2026).

## Em aberto (decisão do autor)

1. **Cadastro aberto:** qualquer pessoa cria conta e gasta a cota das suas chaves. Para uso pessoal,
   coloque `ALLOW_REGISTRATION=false` no `.env`.
2. **Troca de senha:** o aplicativo não tem "esqueci a senha" nem tela para trocá-la.
3. **Um pedido por vez:** no plano com um só processo, uma pesquisa pode prender o site por até três
   minutos no pior caso; o salvamento espera e segue depois.

## Não testado

Gemini, Groq, Tavily e a API da Bíblia de verdade; a tela em um navegador real nesta rodada (o
JavaScript rodou em simulação com jsdom); o servidor do PythonAnywhere. A lista de sites liberados
para contas gratuitas não pôde ser lida até o fim: confirme lá `www.abibliadigital.com.br`.
