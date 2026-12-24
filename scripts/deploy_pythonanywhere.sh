#!/usr/bin/env bash
set -euo pipefail
umask 077

ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

CHECK_ONLY=false
SKIP_INSTALL=false
BACKUP_ARGS=()
for arg in "$@"; do
  case "$arg" in
    --check-only) CHECK_ONLY=true ;;
    --skip-install) SKIP_INSTALL=true ;;
    --allow-new-db|--external-db-backup-confirmed) BACKUP_ARGS+=("$arg") ;;
    *) printf 'Opção desconhecida: %s\n' "$arg" >&2; exit 2 ;;
  esac
done

printf '\n== Exposibot / PythonAnywhere | validação antes do deploy ==\n'
if [[ -n "${VIRTUAL_ENV:-}" && -x "${VIRTUAL_ENV}/bin/python" ]]; then
    VENV_PATH="${VIRTUAL_ENV}"
elif [[ -x "$ROOT/.venv/bin/python" ]]; then
    VENV_PATH="$ROOT/.venv"
elif [[ -x "$ROOT/venv/bin/python" ]]; then
    VENV_PATH="$ROOT/venv"
else
    BASE_PYTHON="${PYTHON_BIN:-}"
    if [[ -z "$BASE_PYTHON" ]]; then
        if command -v python3.13 >/dev/null 2>&1; then
            BASE_PYTHON="$(command -v python3.13)"
        elif command -v python3 >/dev/null 2>&1; then
            BASE_PYTHON="$(command -v python3)"
        else
            BASE_PYTHON="$(command -v python)"
        fi
    fi
    printf 'Criando ambiente isolado do projeto.\n'
    "$BASE_PYTHON" -m venv "$ROOT/.venv"
    VENV_PATH="$ROOT/.venv"
fi
PYTHON="$VENV_PATH/bin/python"
echo "Python de deploy: $PYTHON"
"$PYTHON" -c 'import sys; assert sys.version_info >= (3,11), "Python 3.11 ou superior é obrigatório"'
if ! "$SKIP_INSTALL"; then
    "$PYTHON" -m pip install --upgrade --upgrade-strategy only-if-needed -r requirements.txt
fi
"$PYTHON" -m pip check

# Isolate tests and migration smoke check from the production environment.
# No production database, API secrets or network calls are needed.
TMP_TEST="$(mktemp -d)"
# Um resto na pasta temporária não pode transformar um deploy correto em erro.
trap 'rm -rf "$TMP_TEST" || true' EXIT
mkdir -p "$TMP_TEST/home"
testenv() {
  env -i PATH="$PATH" HOME="$TMP_TEST/home" LANG=C.UTF-8 \
    APP_ENV=testing SECRET_KEY=exposibot-synthetic-deploy-testing-only \
    DATABASE_URL="sqlite:///$TMP_TEST/check.db" PYTHON_DOTENV_DISABLED=1 \
    GEMINI_API_KEY="" GROQ_API_KEY="" TAVILY_API_KEY="" BIBLE_API_TOKEN="" \
    RATELIMIT_STORAGE_URI=memory:// "$PYTHON" "$@"
}
testenv -m compileall -q app.py exposibot tests migrations scripts
testenv -m unittest discover -s tests -v
testenv -m flask --app app db upgrade
testenv -m flask --app app db current
testenv - <<'PY'
from app import app
from exposibot.extensions import db
from sqlalchemy import inspect
with app.app_context():
    inspector = inspect(db.engine)
    for table in ("users", "sermons"):
        assert table in inspector.get_table_names(), table
with app.test_client() as client:
    for endpoint in ("/healthz", "/readyz"):
        result = client.get(endpoint)
        assert result.status_code == 200, endpoint
    assert client.get("/login").status_code == 200
print("Banco sintético, migração, login e readiness: OK")
PY

if "$CHECK_ONLY"; then
    echo "Pré-validação concluída. Banco real e aplicação publicada não foram alterados."
    exit 0
fi

# Snapshot the ACTUAL configured DB after tests, before migrations.
"$PYTHON" -m scripts.backup_sqlite "${BACKUP_ARGS[@]}"
"$PYTHON" -m flask --app app db upgrade
"$PYTHON" -m flask --app app db current
"$PYTHON" - <<'PY'
from app import app
from exposibot.extensions import db
from sqlalchemy import inspect
with app.app_context():
    inspector = inspect(db.engine)
    wanted = {table.name: {column.name for column in table.columns} for table in db.metadata.sorted_tables}
    for table, columns in wanted.items():
        assert table in inspector.get_table_names(), f"Tabela ausente: {table}"
        assert columns <= {column["name"] for column in inspector.get_columns(table)}, f"Esquema incompleto: {table}"
with app.test_client() as client:
    for endpoint in ("/healthz", "/readyz"):
        assert client.get(endpoint).status_code == 200, endpoint
print("Esquema e health/readiness checks: OK")

# Só os nomes: nenhum valor de chave é lido em voz alta nem impresso.
from exposibot.ai_providers import available_providers
ready = available_providers()
if not ready["tavily"]:
    print("AVISO: TAVILY_API_KEY não está no .env. As lentes de pesquisa não vão responder; o resto funciona.")
if not (ready["gemini"] or ready["groq"]):
    print("AVISO: nem GEMINI_API_KEY nem GROQ_API_KEY estão no .env. A IA não vai responder.")
if ready["tavily"] and (ready["gemini"] or ready["groq"]):
    print("Chaves de pesquisa e IA presentes no .env (validade e cota não foram testadas).")
PY

printf '\nDeploy de código validado (sem Reload automático).\n'
printf 'Virtualenv usado: %s\n' "$VENV_PATH"
printf 'Confirme no painel Web do PythonAnywhere o mesmo virtualenv, e só então clique em Reload.\n'
