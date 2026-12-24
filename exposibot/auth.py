import re
import secrets

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user

from exposibot.extensions import db, limiter, login_manager
from exposibot.models import User
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

bp = Blueprint("auth", __name__)

# A non-account hash reduces account-enumeration timing differences on invalid login.
_DUMMY_HASH = generate_password_hash(secrets.token_urlsafe(24))
_EMAIL_RE = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


@login_manager.unauthorized_handler
def unauthorized():
    if request.path.startswith("/api/"):
        return jsonify({"error": "Sessão expirada. Faça login novamente."}), 401
    flash("Faça login para continuar.", "message")
    return redirect(url_for("auth.login"))


@login_manager.user_loader
def load_user(user_id):
    try:
        user_id = int(user_id)
        return db.session.get(User, user_id) if 0 < user_id < 2**63 else None
    except (TypeError, ValueError):
        return None


@bp.route("/register", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.dashboard"))

    if not current_app.config["ALLOW_REGISTRATION"]:
        abort(403, description="Novos cadastros temporariamente indisponíveis.")

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not name or not email or not password:
            flash("Preencha todos os campos.", "error")
        elif len(name) > 120 or len(email) > 255:
            flash("Nome ou e-mail excede o tamanho permitido.", "error")
        elif not _EMAIL_RE.fullmatch(email) or any(ord(ch) < 32 for ch in name + email):
            flash("Preencha um nome e e-mail válidos.", "error")
        elif len(password) < 10:
            flash("A senha precisa ter ao menos 10 caracteres.", "error")
        elif len(password) > 256:
            flash("A senha excede o tamanho permitido.", "error")
        elif User.query.filter_by(email=email).first():
            flash("Não foi possível criar a conta com esses dados.", "error")
        else:
            user = User(name=name, email=email)
            user.set_password(password)
            db.session.add(user)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                flash("Não foi possível criar a conta com esses dados.", "error")
                return render_template("register.html")
            # Rotate the session state after privilege change to reduce session-fixation risk.
            session.clear()
            session["_csrf_token"] = secrets.token_urlsafe(32)
            login_user(user)
            return redirect(url_for("dashboard.dashboard"))

    return render_template("register.html")


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if len(email) > 255 or len(password) > 256:
            flash("E-mail ou senha inválidos.", "error")
            return render_template("login.html")

        user = User.query.filter_by(email=email).first()

        valid = user.check_password(password) if user else check_password_hash(_DUMMY_HASH, password)
        if user and valid:
            # Discard any pre-authentication session state before binding the account.
            session.clear()
            session["_csrf_token"] = secrets.token_urlsafe(32)
            login_user(user)
            return redirect(url_for("dashboard.dashboard"))

        flash("E-mail ou senha inválidos.", "error")

    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    # Drop authentication and the old CSRF token, while retaining Flask-Login's
    # remember-cookie clearing marker if an older session contained one.
    remember_clear = session.get("_remember") == "clear"
    session.clear()
    if remember_clear:
        session["_remember"] = "clear"
    return redirect(url_for("auth.login"))
