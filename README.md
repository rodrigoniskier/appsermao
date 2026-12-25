# ExposiBot

### Workspace de pesquisa e preparação de conteúdo com IA

O **ExposiBot** é uma aplicação web em Flask criada para organizar um fluxo de trabalho que combina pesquisa, coleta de material, análise assistida por IA, estruturação e produção de documentos.

O projeto nasceu de uma necessidade concreta: evitar que pesquisa, notas, sugestões de IA e estrutura final fiquem espalhadas entre diferentes ferramentas. A aplicação reúne essas etapas em um único ambiente de trabalho.

## Problema, público e resultado

**Problema.** Pesquisa, notas, sugestões de IA e estrutura final do trabalho ficam espalhadas entre ferramentas diferentes.

**Para quem.** Quem prepara conteúdo e documentos a partir de pesquisa e precisa reunir tudo em um só ambiente. O projeto nasceu de uma necessidade concreta do autor.

**O que entrega.** Workspace que separa fontes e ferramentas, resultado da análise, material coletado e estrutura final, com pesquisa externa, análise assistida por IA e geração de documentos DOCX.

**Tecnologias.** Python, Flask, SQLAlchemy, Gemini API, Groq API, Tavily, Pydantic, python-docx, unittest.

**Qualidade e evidências.** 95 testes automatizados; workflow de testes no GitHub Actions; validação de dados, sanitização de conteúdo e rate limiting. Licença MIT.

## O que o projeto demonstra

- aplicação Flask estruturada em pacote;
- autenticação e persistência com SQLAlchemy;
- migrações de banco de dados;
- integração com diferentes provedores de IA;
- pesquisa externa com Tavily;
- geração de documentos DOCX;
- validação de dados;
- sanitização de conteúdo;
- rate limiting;
- configuração por variáveis de ambiente;
- testes automatizados;
- interface responsiva com design system próprio.

## Stack

- **Backend:** Python, Flask
- **Persistência:** Flask-SQLAlchemy, Flask-Migrate
- **Autenticação:** Flask-Login
- **IA:** Google Gemini e Groq
- **Pesquisa:** Tavily
- **Documentos:** python-docx
- **Validação:** Pydantic
- **Segurança:** Flask-Limiter, nh3
- **Testes:** unittest

## Arquitetura do produto

A interface foi pensada como um workspace, e não como um simples chat.

O fluxo separa visualmente:

1. **fontes e ferramentas**;
2. **resultado da análise**;
3. **material coletado e organizado**;
4. **estrutura final do trabalho**.

O design segue um sistema próprio documentado em [DESIGN.md](DESIGN.md), com atenção a hierarquia visual, responsividade, contraste e consistência.

## Configuração local

Requer Python 3.11+.

```bash
git clone https://github.com/rodrigoniskier/appsermao.git
cd appsermao

python -m venv .venv
source .venv/bin/activate   # Linux/macOS
# .venv\Scripts\activate  # Windows

pip install -r requirements.txt
cp .env.example .env
```

Configure no arquivo `.env` os serviços que deseja utilizar. As chaves de API **não devem ser versionadas**.

Depois:

```bash
python app.py
```

## Variáveis de ambiente

O arquivo [.env.example](.env.example) documenta as configurações disponíveis, incluindo:

- `SECRET_KEY`;
- `DATABASE_URL`;
- `GROQ_API_KEY`;
- `GEMINI_API_KEY`;
- `TAVILY_API_KEY`;
- `APP_TIMEZONE` (opcional, padrão `America/Fortaleza`);
- configuração de rate limiting.

SQLite pode ser utilizado para desenvolvimento local; a aplicação também aceita banco configurado por `DATABASE_URL`.

## Pesquisa reformada com evidências rastreáveis

O modo de pesquisa automática usa uma seleção explícita de fontes reformadas **clássicas** e
**contemporâneas**. A consulta é feita por categoria, com validação de origem; somente resultados
aceitos pela política entram no corpus. A IA sintetiza esse corpus e não é tratada como fonte.
Quando não há material suficiente em ambas as categorias ou o serviço de busca falha, a
aplicação informa a indisponibilidade em vez de inventar uma resposta. `TAVILY_API_KEY` é necessária
para pesquisa automática; Gemini ou Groq são utilizados para análise e estruturação, conforme
a configuração existente. Não é necessário cadastrar novos provedores pagos.

A lista de fontes permitidas e seus critérios ficam em `exposibot/source_policy.py`.
A curadoria de domínios reduz o risco de resultados incompatíveis, mas **não certifica a exegese,
a doutrina, a autoria, o contexto ou a precisão das informações produzidas pela IA**. Os trechos
são evidências recuperadas por busca, não uma comprovação independente de todas as afirmações.
Verifique cada fonte original, referência bíblica, citação, interpretação, aplicação e ilustração
antes de utilizar material no púlpito. O responsável pela pesquisa e pelo sermão é o autor humano.
Cada parágrafo exibido cita ao menos um trecho recuperado. O que a IA escreve sem fonte, com fonte
inexistente ou com links próprios é retirado, com aviso na tela; se nada restar, a análise é recusada
e o motivo aparece. Para investigar uma falha no servidor: `python -m scripts.diagnostico` (mostra só
situação, tempos e motivos; usa uma análise da cota gratuita).
Não use fontes às quais não possua acesso ou licença; não reproduza extensamente obras protegidas.

O aplicativo compara com a Bíblia Livre a citação entre aspas ligada a uma referência com capítulo e
versículo: a que não confere e a referência inexistente saem marcadas no texto. Grego, hebraico, doutrina,
autoria e citações sem referência ao lado não são conferidos.

## Texto bíblico

O texto mostrado é o da **Bíblia Livre (BLIVRE)**, © Diego Santos, Mario Sérgio e Marco Teles, sob a
[licença Creative Commons Atribuição 3.0 Brasil](https://creativecommons.org/licenses/by/3.0/br/), e
acompanha o aplicativo: não depende de serviço externo. Origem, versão e alterações estão em
[exposibot/data/biblia_livre/LICENCA.md](exposibot/data/biblia_livre/LICENCA.md).

## Qualidade e manutenção

O repositório inclui:

- suíte de testes;
- scripts auxiliares;
- migrações;
- documentação de deploy;
- design system;
- separação entre configuração e credenciais.

Para desenvolvimento:

```bash
pip install -r requirements-dev.txt
python -m unittest discover -s tests
```

## Por que este projeto faz parte do meu portfólio

O ExposiBot representa bem o tipo de problema que gosto de resolver: **transformar um processo intelectual complexo em um fluxo digital organizado**, combinando software tradicional, IA e experiência de usuário.

---

Desenvolvido por [Rodrigo Niskier](https://github.com/rodrigoniskier).
