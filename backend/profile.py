"""Edición del perfil de la cuenta autenticada."""

import re
import uuid
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request, session
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from backend.inventory import begin_write
from backend.models import UsuarioDB
from backend.permissions import ROLE_PERMISSIONS, WAITER_EMAIL, current_user
from modelos import db


profile = Blueprint("profile", __name__, url_prefix="/api/profile")
MAX_PHOTO_BYTES = 2 * 1024 * 1024


def profile_response(user):
    return {"user": {**user.to_dict(), "permisos": ROLE_PERMISSIONS.get(user.rol, [])}}


@profile.get("")
def get_profile():
    user = current_user()
    if user is None:
        return jsonify({"error": "Inicia sesión para ver tu perfil."}), 401
    return jsonify(profile_response(user))


@profile.patch("")
def update_profile():
    begin_write()
    user = current_user()
    if user is None:
        return jsonify({"error": "Inicia sesión para modificar tu perfil."}), 401
    db.session.refresh(user)
    if not user.activo or session.get("session_version") != user.session_version:
        session.clear()
        return jsonify({"error": "Tu sesión venció. Vuelve a ingresar."}), 401
    data = (request.get_json(silent=True) or {}) if request.is_json else request.form
    confirmed = data.get("confirmar_cambios") is True if request.is_json else data.get("confirmar_cambios") == "true"
    if not confirmed:
        return jsonify({"error": "Confirma que deseas guardar los cambios."}), 400
    name = data.get("nombre", user.nombre)
    email = data.get("email", user.email)
    current_password = data.get("password_actual", "")
    new_password = data.get("password_nueva", "")
    confirmation = data.get("password_confirmacion", "")
    if not all(isinstance(value, str) for value in (name, email, current_password, new_password, confirmation)):
        return jsonify({"error": "Revisa los datos del perfil."}), 400
    name, email = name.strip(), email.strip().lower()
    if not name or len(name) > 120:
        return jsonify({"error": "Escribe un nombre de hasta 120 caracteres."}), 400
    if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify({"error": "Escribe un correo electrónico válido."}), 400
    if email == WAITER_EMAIL and user.rol != "mesero":
        return jsonify({"error": "Ese correo está reservado para la cuenta de mesero."}), 409
    duplicate = UsuarioDB.query.filter(db.func.lower(UsuarioDB.email) == email, UsuarioDB.id != user.id).first()
    if duplicate:
        return jsonify({"error": "Ya existe otra cuenta con ese correo."}), 409
    credentials_changed = email != user.email.lower() or bool(new_password)
    if credentials_changed and not check_password_hash(user.password_hash, current_password):
        return jsonify({"error": "La contraseña actual es incorrecta."}), 403
    if new_password:
        minimum = 8 if user.rol == "cliente" else 12
        if not minimum <= len(new_password) <= 256 or new_password != new_password.strip():
            return jsonify({"error": f"La contraseña nueva debe tener de {minimum} a 256 caracteres y sin espacios en los extremos."}), 400
        if new_password != confirmation:
            return jsonify({"error": "Las contraseñas nuevas no coinciden."}), 400

    photo = request.files.get("foto")
    photo_content = None
    extension = ""
    if photo and photo.filename:
        extension = photo.filename.rsplit(".", 1)[-1].lower()
        photo_content = photo.read(MAX_PHOTO_BYTES + 1)
        if len(photo_content) > MAX_PHOTO_BYTES:
            return jsonify({"error": "La foto debe pesar como máximo 2 MB."}), 400
        valid_photo = (
            extension in {"jpg", "jpeg"} and photo_content.startswith(b"\xff\xd8\xff")
            or extension == "png" and photo_content.startswith(b"\x89PNG\r\n\x1a\n")
            or extension == "webp" and photo_content[:4] == b"RIFF" and photo_content[8:12] == b"WEBP"
        )
        if not valid_photo:
            return jsonify({"error": "Selecciona una foto JPG, PNG o WEBP válida."}), 400
    remove_photo = data.get("quitar_foto") is True if request.is_json else data.get("quitar_foto") == "true"
    new_file = None
    try:
        if photo_content is not None:
            folder = Path(current_app.config["UPLOAD_FOLDER"])
            folder.mkdir(parents=True, exist_ok=True)
            new_file = folder / f"perfil-{uuid.uuid4().hex}.{extension}"
            new_file.write_bytes(photo_content)
            user.foto_perfil = f"/api/uploads/{new_file.name}"
        elif remove_photo:
            user.foto_perfil = ""
        user.nombre = name
        user.email = email
        if new_password:
            user.password_hash = generate_password_hash(new_password)
        if credentials_changed:
            user.session_version += 1
        db.session.commit()
    except (IntegrityError, OSError) as error:
        db.session.rollback()
        if new_file:
            try:
                new_file.unlink(missing_ok=True)
            except OSError:
                current_app.logger.warning("No se pudo retirar una foto de perfil incompleta.")
        if isinstance(error, IntegrityError):
            return jsonify({"error": "Ya existe otra cuenta con ese correo."}), 409
        return jsonify({"error": "No se pudo guardar la foto. Inténtalo de nuevo."}), 503
    session["session_version"] = user.session_version
    return jsonify({**profile_response(user), "mensaje": "Cambios guardados."})
