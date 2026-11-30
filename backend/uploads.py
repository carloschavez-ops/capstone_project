"""Imágenes persistentes en PostgreSQL y compatibilidad con los archivos locales."""

import hashlib
import io
import mimetypes
from datetime import datetime, timezone
from pathlib import Path

from flask import abort, current_app, send_file, send_from_directory

from modelos import db


class ArchivoSubidoDB(db.Model):
    __tablename__ = "archivos_subidos"

    nombre = db.Column(db.String(300), primary_key=True)
    contenido = db.Column(db.LargeBinary, nullable=False)
    tipo_mime = db.Column(db.String(100), nullable=False)
    creado_en = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


def save_upload(content, filename):
    if Path(filename).name != filename or "/" in filename or "\\" in filename:
        raise ValueError("El nombre del archivo no es válido.")
    if db.engine.dialect.name == "postgresql":
        mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        db.session.add(ArchivoSubidoDB(nombre=filename, contenido=content, tipo_mime=mime))
    else:
        folder = Path(current_app.config["UPLOAD_FOLDER"])
        folder.mkdir(parents=True, exist_ok=True)
        (folder / filename).write_bytes(content)


def discard_upload(filename):
    if db.engine.dialect.name == "sqlite":
        (Path(current_app.config["UPLOAD_FOLDER"]) / filename).unlink(missing_ok=True)


def uploaded_response(filename):
    if Path(filename).name != filename or "/" in filename or "\\" in filename:
        abort(404)
    stored = db.session.get(ArchivoSubidoDB, filename)
    if stored:
        return send_file(io.BytesIO(stored.contenido), mimetype=stored.tipo_mime,
                         download_name=filename, etag=hashlib.sha256(stored.contenido).hexdigest())
    if db.engine.dialect.name == "postgresql":
        abort(404)
    return send_from_directory(current_app.config["UPLOAD_FOLDER"], filename)
