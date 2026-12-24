import hmac
import json
import os
import re
import secrets
import time
import uuid
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv
from flask import Flask, abort, g, jsonify, request, session
from flask_login import current_user
from sqlalchemy import text
from werkzeug.exceptions import HTTPException

from exposibot.extensions import db, limiter, login_manager, migrate
from exposibot.security import AUDIT_NOTICE, render_markdown


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_environment():
    pa_env = os.path.join(os.path.expanduser("~/mysite"), ".env")
    if os.path.exists(pa_env):
        load_dotenv(pa_env)
    else:
        load_dotenv()


def _load_or_create_secret_key(instance_path):
    configured_key = os.getenv("SECRET_KEY")
    if configured_key and configured_key.strip():
        return configured_key

    if os.getenv("APP_ENV", "").lower() == "production":
        raise RuntimeError("SECRET_KEY é obrigatória quando APP_ENV=production.")

    os.makedirs(instance_path, exist_ok=True)
    key_path = os.path.join(instance_path, ".secret_key")
    try:
        with open(key_path, "r", encoding="utf-8") as key_file:
            existing_key = key_file.read().strip()
            if existing_key:
                return existing_key
    except FileNotFoundError:
        pass

    generated_key = secrets.token_urlsafe(48)
    # O_EXCL prevents concurrent app factories from replacing one another's key.
    try:
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as key_file:
            key_file.write(generated_key)
        return generated_key
    except FileExistsError:
        # Another process may still be writing the new key.
        for _ in range(20):
            with open(key_path, "r", encoding="utf-8") as key_file:
                existing_key = key_file.read().strip()
            if existing_key:
                return existing_key
            time.sleep(0.05)
        raise RuntimeError("Chave de sessão local indisponível; configure SECRET_KEY.")


def _local_timezone():
    try:
        return ZoneInfo((os.getenv("APP_TIMEZONE") or "").strip() or "America/Fortaleza")
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return timezone(timedelta(hours=-3))


def _local_datetime(value):
    """Datas são gravadas em UTC; mostra no fuso local."""
    if value is None:
        return "data não registrada"
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(_local_timezone()).strftime("%d/%m/%Y %H:%M")


STATUS_LABELS = {"research": "Pesquisa", "outline": "Esboço", "final": "Final"}


def _csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def create_app(test_config=None):
    # Never load production dotenv or create a persistent secret in isolated tests.
    if test_config is None:
        _load_environment()

    app = Flask(
        __name__,
        template_folder=os.path.join(PROJECT_ROOT, "templates"),
        static_folder=os.path.join(PROJECT_ROOT, "static"),
    )
    if test_config is None:
        os.makedirs(app.instance_path, exist_ok=True)

    is_production = test_config is None and os.getenv("APP_ENV", "").lower() == "production"
    sqlite_fallback = "sqlite:///" + os.path.join(app.instance_path, "exposibot.db")
    if test_config is None:
        database_url = (os.getenv("DATABASE_URL") or "").strip() or sqlite_fallback
        rate_storage = (os.getenv("RATELIMIT_STORAGE_URI") or "").strip() or "memory://"
    else:
        database_url = "sqlite:///:memory:"
        rate_storage = "memory://"

    app.config.update(
        SECRET_KEY=_load_or_create_secret_key(app.instance_path) if test_config is None else secrets.token_urlsafe(48),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=is_production,
        ALLOW_REGISTRATION=(os.getenv("ALLOW_REGISTRATION", "true").strip().lower() not in {"false", "0", "off", "no"}) if test_config is None else True,
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
        SQLALCHEMY_DATABASE_URI=database_url,
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        RATELIMIT_STORAGE_URI=rate_storage,
        JSON_SORT_KEYS=False,
    )
    if test_config:
        app.config.update(test_config)

    if is_production and (len(app.secret_key) < 32 or len(set(app.secret_key)) < 10):
        # Do not unexpectedly rotate or reject an existing production key; alert
        # locally without exposing its value. Operators must rotate weak keys.
        app.logger.warning("SECRET_KEY de produção possivelmente fraca. Revise e gere uma chave aleatória longa; uma troca invalida sessões.")

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    limiter.init_app(app)

    app.jinja_env.filters["markdown"] = render_markdown
    app.jinja_env.filters["local_datetime"] = _local_datetime
    app.jinja_env.filters["status_label"] = lambda value: STATUS_LABELS.get(value, "Pesquisa")
    app.jinja_env.globals["csrf_token"] = _csrf_token
    app.jinja_env.globals["audit_notice"] = AUDIT_NOTICE

    @app.errorhandler(HTTPException)
    def handle_http_error(exc):
        if not request.path.startswith("/api/"):
            return exc
        errors = {
            400: "Solicitação inválida.", 401: "Sessão expirada. Faça login novamente.",
            403: "Acesso não autorizado.", 404: "Recurso não encontrado.",
            405: "Método inválido.", 409: "Conflito de atualização.",
            413: "Solicitação excede o tamanho permitido.",
            415: "Formato de dados não suportado.", 429: "Limite de solicitações atingido. Aguarde.",
            500: "Não foi possível concluir a operação.",
        }
        response = jsonify({"error": errors.get(exc.code, "Não foi possível concluir a operação.")})
        response.status_code = exc.code
        # Preserve status-specific headers such as Allow and Retry-After.
        for name, value in exc.get_response().headers.items():
            if name.lower() not in {"content-type", "content-length"}:
                response.headers[name] = value
        return response

    @app.before_request
    def begin_request():
        g.request_started = time.perf_counter()
        incoming = request.headers.get("X-Request-ID", "").strip()
        g.request_id = incoming if re.fullmatch(r"[A-Za-z0-9._:-]{1,100}", incoming) else uuid.uuid4().hex

        if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
            return None

        if request.path.startswith("/api/") and not current_user.is_authenticated:
            abort(401)

        expected = session.get("_csrf_token")
        supplied = (
            request.headers.get("X-CSRFToken", "")
            if request.is_json
            else request.form.get("csrf_token", "")
        )
        if (not isinstance(expected, str) or not expected or not supplied
                or not hmac.compare_digest(expected.encode("utf-8"), supplied.encode("utf-8"))):
            abort(400, description="Token CSRF ausente ou inválido.")
        return None

    @app.after_request
    def finalize_request(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        # Sermons, API output and authenticated exports must not be retained by browser/proxy caches.
        if not request.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store, private"
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; base-uri 'self'; form-action 'self'; "
            "frame-ancestors 'self'; object-src 'none'",
        )
        if is_production:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )

        request_id = getattr(g, "request_id", uuid.uuid4().hex)
        response.headers.setdefault("X-Request-ID", request_id)
        started = getattr(g, "request_started", None)
        duration_ms = round((time.perf_counter() - started) * 1000, 1) if started else None
        if not app.config.get("TESTING"):
            app.logger.info(
                json.dumps(
                    {
                        "event": "http_request",
                        "request_id": request_id,
                        "method": request.method,
                        "path": request.path,
                        "status": response.status_code,
                        "duration_ms": duration_ms,
                    },
                    ensure_ascii=False,
                )
            )
        return response

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz():
        try:
            db.session.execute(text("SELECT 1"))
            # Verify the schema used by the application, not merely connectivity.
            db.session.execute(text("SELECT id, email, password_hash FROM users WHERE 1=0"))
            db.session.execute(text("SELECT id, user_id, reference, research_notes, outline, passage_cache, updated_at FROM sermons WHERE 1=0"))
            return {"status": "ready"}
        except Exception:
            app.logger.warning("Database/schema readiness check failed")
            return {"status": "unavailable"}, 503

    from exposibot import auth, routes_api, routes_dashboard

    app.register_blueprint(auth.bp)
    app.register_blueprint(routes_dashboard.bp)
    app.register_blueprint(routes_api.bp)

    return app
