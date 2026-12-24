import ipaddress
import os

from flask import request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager, current_user
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy


db = SQLAlchemy()
migrate = Migrate()


def client_address():
    """IP do visitante. No PythonAnywhere, REMOTE_ADDR é sempre o do balanceador.

    O cabeçalho X-Real-IP é escrito pelo balanceador e só é aceito naquele ambiente; em
    qualquer outro lugar o visitante poderia forjá-lo para escapar dos limites.
    """
    if os.getenv("PYTHONANYWHERE_DOMAIN") or os.getenv("PYTHONANYWHERE_SITE"):
        try:
            return str(ipaddress.ip_address(request.headers.get("X-Real-IP", "").strip()))
        except ValueError:
            pass
    return get_remote_address()


limiter = Limiter(key_func=client_address, default_limits=[])


def authenticated_rate_key():
    """Keep AI request throttles tied to the account even across IP changes."""
    if current_user.is_authenticated:
        return f"user:{current_user.get_id()}"
    return f"ip:{client_address()}"


login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message = "Faça login para continuar."
