# Atualização do ExposiBot no PythonAnywhere

## Pré-requisitos

O aplicativo em produção usa `~/mysite`; preserve o arquivo `.env`, o banco de dados original
e a configuração do WSGI/Web. Não copie `.env.example` sobre `.env`. Nunca publique credenciais.
Mantenha a configuração de produção e o segredo de sessão já existente:

- `APP_ENV=production`, `SECRET_KEY` forte e privada.
- Pelo menos uma chave de modelo configurada (`GEMINI_API_KEY` ou `GROQ_API_KEY`).
- **`TAVILY_API_KEY` agora é necessária para pesquisar fontes automaticamente.**
  Sem serviço de busca disponível e resultados nas duas categorias, a IA não gera pesquisa
  supostamente documentada. A edição manual de notas e esboços continua disponível.
- `DATABASE_URL`: preserve o valor atual. Se não estiver definido, usa-se o SQLite local
  `instance/exposibot.db`.
- `ALLOW_REGISTRATION=false` é recomendado se o painel for de uso pessoal. O padrão preserva
  o cadastro existente; a opção não desativa o login de usuários cadastrados.
- `RATELIMIT_STORAGE_URI`: `memory://` para um único processo; várias instâncias precisam de
  armazenamento compartilhado já autorizado. Não contrate serviço adicional sem decisão do responsável.

## Atualização normal

1. Na aba **Web**, copie o caminho do campo **Virtualenv**. Se a página avisar que o site
   expirou, use o botão que prorroga a data; sem isso ele não abre, mesmo atualizado.
2. No Bash, ative esse ambiente (troque só o caminho):

```bash
source CAMINHO_DO_VIRTUALENV/bin/activate
```

3. Cole o bloco inteiro. Ele guarda uma cópia do banco e do `.env` fora do projeto e para no
   primeiro erro, antes de mudar qualquer coisa:

```bash
cd ~/mysite && git status --short &&
B=~/copia-exposibot-$(date +%Y%m%d-%H%M%S) && mkdir -m 700 "$B" &&
git rev-parse HEAD > "$B/commit-anterior.txt" && cp -p .env "$B/" &&
test -f instance/exposibot.db &&
python -c "import sqlite3,sys; a=sqlite3.connect('instance/exposibot.db'); b=sqlite3.connect(sys.argv[1]); a.backup(b); print('Cópia do banco:', b.execute('pragma integrity_check').fetchone()[0])" "$B/exposibot.db" &&
test "$(git branch --show-current)" = main &&
test -z "$(git status --porcelain --untracked-files=no)" &&
git pull --ff-only origin main &&
bash scripts/deploy_pythonanywhere.sh &&
echo "PRONTO: agora clique em Reload na aba Web. Cópia em $B"
```

4. Só depois da palavra **PRONTO**, clique em **Reload** na aba **Web**.

Se parar **depois** do `git pull`, o código novo já está no disco e o Python antigo continua
rodando: as páginas podem falhar ou não salvar. Não edite sermões até terminar. Corrigida a causa,
retome na mesma janela, sem refazer a cópia:

```bash
cd ~/mysite && git pull --ff-only origin main && bash scripts/deploy_pythonanywhere.sh &&
echo "PRONTO: agora clique em Reload na aba Web."
```

Se parar sem PRONTO, não clique em Reload. Linhas começando com ` M` no início indicam arquivos
do projeto alterados no servidor: preserve-os antes de atualizar. Não execute `git reset --hard`
nem `git clean`. Se o banco estiver em outro lugar (`DATABASE_URL` no `.env`), ajuste o caminho
`instance/exposibot.db` ou use `--external-db-backup-confirmed` conforme abaixo.

O script respeita o virtualenv ativo e não instala pacotes no ambiente global. Sem ambiente ativo,
usa `.venv` ou `venv` do projeto; se não houver nenhum, cria `.venv` com Python 3.11 ou superior, e
então o caminho precisa ser colocado no campo **Virtualenv**.

### Voltar à versão anterior

Esta atualização não muda a estrutura do banco. Para voltar o código:

```bash
ls -d ~/copia-exposibot-*
cd ~/mysite && git switch --detach "$(cat PASTA_DA_COPIA/commit-anterior.txt)"
```

Use a pasta criada na **primeira** tentativa desta atualização: numa segunda tentativa, o commit
anotado já é o novo.

Depois clique em **Reload**. Para retomar a versão nova: `cd ~/mysite && git switch main` e **Reload**.

O script:

1. atualiza dependências compatíveis no virtualenv selecionado, sem alterar os secrets;
2. executa `pip check`, compilação, todos os testes e uma migração em SQLite temporário
   com chaves falsas/ausentes e ambiente isolado;
3. cria **cópia consistente do banco SQLite realmente configurado**, inclusive dados
   confirmados em WAL, com verificação de integridade e permissão restrita; para banco externo,
   exige confirmação explícita de que o backup foi feito e verificado;
4. executa migrações e confirma o esquema e indicadores de saúde no ambiente de produção;
5. finaliza sem recarregar automaticamente o aplicativo.

O modo `bash scripts/deploy_pythonanywhere.sh --check-only` executa a pré-validação e
instala/atualiza dependências, mas não abre nem migra o banco real. Se as dependências já estiverem
corretas, pode-se acrescentar `--skip-install`. As verificações não chamam APIs reais.

Se estiver instalando em um local **novo e vazio**, e apenas nessa situação, use `--allow-new-db`.
Se utilizar banco externo, faça e teste um backup com as ferramentas do provedor; somente então
execute com `--external-db-backup-confirmed`. Não utilize essas opções para contornar erros de uma
instalação existente.

## Após validação

Abra a aba **Web** do PythonAnywhere, confira que o campo **Virtualenv** corresponde exatamente
ao caminho exibido pelo script e clique em **Reload** somente se tudo passou.
Não altere o WSGI, o domínio, o volume ou a conta.

Verifique:

```bash
curl -fsS https://niskierrodrigo.pythonanywhere.com/healthz
curl -fsS https://niskierrodrigo.pythonanywhere.com/readyz
```

As respostas esperadas são `{"status":"ok"}` e `{"status":"ready"}`. Esses indicadores não provam
que o serviço externo de busca/modelos está disponível. Faça um ensaio com passagem fictícia ou
pública, sem informações pastorais confidenciais, verificando os links das duas categorias.
Se uma análise mostrar erro, rode `python -m scripts.diagnostico` na pasta do aplicativo, com o
virtualenv ativo: ele mostra só situação, tempo e motivo de cada serviço, sem chaves nem textos.
Não faça buscas de teste em massa (limites e preços dos provedores podem mudar).
A [lista pública de acesso do PythonAnywhere](https://www.pythonanywhere.com/whitelist/),
consultada em 24/12/2026, inclui `api.tavily.com`, `api.groq.com` e `.googleapis.com`.
Isso é evidência de configuração geral, não confirmação de disponibilidade no seu processo,
de suas chaves/cotas nem dos resultados. Não tente contornar bloqueios do provedor.

## Se algo falhar

- Não clique em Reload. Preserve o log sem chaves, o commit anterior e o backup indicado.
- Não apague arquivos no diretório `instance/`, não execute `flask db downgrade` às cegas
  e não substitua o banco ativo enquanto o serviço estiver operando.
- Esta atualização não requer migração destrutiva nova. Para retornar ao código anterior,
  preserve alterações locais e confirme o commit anotado e a compatibilidade do ambiente.
  Restauração de backup deve ocorrer em manutenção, com serviço parado, e ser verificada
  antes de restabelecer acesso; não restaure automaticamente apenas por falha de API.
