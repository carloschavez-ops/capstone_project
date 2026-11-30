"""Traslado transaccional entre SQLite y PostgreSQL, incluidas las imágenes."""

import mimetypes
import tempfile
from pathlib import Path

from flask import current_app
from sqlalchemy import Boolean, Integer, MetaData, Table, create_engine, func, inspect, select, text

from backend.backups import create_backup
from backend.database import STARTUP_LOCK, WRITE_LOCK, protect_tables
from backend.uploads import ArchivoSubidoDB
from modelos import db


def register_models():
    # Registra el esquema completo para las herramientas ejecutadas fuera de Flask.
    from backend import models, inventory_models, operations_models, security  # noqa: F401


def copy_table(source, destination, source_table, target_table):
    rows = source.execute(select(source_table)).mappings()
    copied = 0
    for batch in iter(lambda: rows.fetchmany(100), []):
        values = []
        for row in batch:
            entry = {}
            for column in target_table.columns:
                if column.name in row:
                    value = row[column.name]
                    entry[column.name] = bool(value) if value is not None and isinstance(column.type, Boolean) else value
            values.append(entry)
        destination.execute(target_table.insert(), values)
        copied += len(values)
    return copied


def import_sqlite(source_path, target_engine, uploads_path):
    """Importa en un destino vacío. Los errores revierten todas las filas."""
    register_models()
    source_path = Path(source_path).resolve(strict=True)
    if target_engine.dialect.name != "postgresql":
        raise ValueError("El destino debe ser una base PostgreSQL.")
    source_engine = create_engine(f"sqlite:///{source_path.as_posix()}")
    try:
        source_names = set(inspect(source_engine).get_table_names())
        if not {"usuarios", "pedidos", "menu_items"}.issubset(source_names):
            raise ValueError("El archivo de origen no corresponde al proyecto Pizza Pronto.")
        with source_engine.connect() as source, target_engine.begin() as target:
            target.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": STARTUP_LOCK})
            target.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": WRITE_LOCK})
            db.metadata.create_all(target)
            for table in db.metadata.sorted_tables:
                if target.execute(select(func.count()).select_from(table)).scalar():
                    raise ValueError("El destino ya contiene datos de Pizza Pronto. La importación requiere tablas vacías para conservar los identificadores.")
            counts = {}
            for table in db.metadata.sorted_tables:
                if table.name in source_names:
                    original = Table(table.name, MetaData(), autoload_with=source)
                    counts[table.name] = copy_table(source, target, original, table)
            folder = Path(uploads_path)
            if folder.is_dir():
                for path in sorted(folder.iterdir()):
                    if path.is_symlink() or not path.is_file():
                        raise ValueError("La carpeta de imágenes debe contener archivos regulares.")
                    current = target.execute(select(ArchivoSubidoDB.contenido).where(ArchivoSubidoDB.nombre == path.name)).scalar_one_or_none()
                    content = path.read_bytes()
                    if current is not None:
                        if bytes(current) != content:
                            raise ValueError("Una imagen tiene contenido diferente en el archivo y en la base de origen.")
                        continue
                    target.execute(ArchivoSubidoDB.__table__.insert().values(
                        nombre=path.name, contenido=content,
                        tipo_mime=mimetypes.guess_type(path.name)[0] or "application/octet-stream"))
            for table_name, column_name in (("usuarios", "foto_perfil"), ("pizzas", "imagen"), ("menu_items", "imagen")):
                table = db.metadata.tables[table_name]
                for image in target.execute(select(table.c[column_name])).scalars():
                    if image and image.startswith("/api/uploads/"):
                        filename = image.removeprefix("/api/uploads/")
                        if target.execute(select(ArchivoSubidoDB.nombre).where(ArchivoSubidoDB.nombre == filename)).scalar() is None:
                            raise ValueError(f"Falta la imagen referenciada {filename}.")
            for name, expected in counts.items():
                if name != "archivos_subidos":
                    actual = target.execute(select(func.count()).select_from(db.metadata.tables[name])).scalar()
                    if actual != expected:
                        raise ValueError(f"El conteo de {name} no coincide con el origen.")
            for table in db.metadata.sorted_tables:
                keys = list(table.primary_key.columns)
                if len(keys) == 1 and isinstance(keys[0].type, Integer):
                    sequence = target.execute(text("SELECT pg_get_serial_sequence(:table, :column)"),
                                              {"table": table.name, "column": keys[0].name}).scalar()
                    if sequence:
                        maximum = target.execute(select(func.max(keys[0]))).scalar()
                        target.execute(text("SELECT setval(CAST(:sequence AS regclass), :value, :called)"),
                                       {"sequence": sequence, "value": max(maximum or 0, 1), "called": maximum is not None})
            protect_tables(target)
            return {"tablas": counts, "imagenes": target.execute(select(func.count()).select_from(ArchivoSubidoDB)).scalar()}
    finally:
        source_engine.dispose()


def postgres_backup():
    """Instantánea consistente que conserva el formato ZIP de recuperación."""
    with tempfile.TemporaryDirectory(prefix="pizza-cloud-backup-") as temporary:
        root = Path(temporary)
        snapshot = root / "database.sqlite3"
        folder = root / "uploads"
        folder.mkdir()
        local = create_engine(f"sqlite:///{snapshot.as_posix()}")
        try:
            with db.engine.connect().execution_options(isolation_level="REPEATABLE READ") as source:
                with source.begin(), local.begin() as destination:
                    db.metadata.create_all(destination)
                    for table in db.metadata.sorted_tables:
                        copy_table(source, destination, table, table)
                    for row in source.execute(select(ArchivoSubidoDB.__table__)).mappings():
                        if Path(row["nombre"]).name != row["nombre"] or "/" in row["nombre"] or "\\" in row["nombre"]:
                            raise ValueError("La base contiene una imagen con nombre no válido.")
                        (folder / row["nombre"]).write_bytes(row["contenido"])
            return create_backup(snapshot, folder, current_app.config["BACKUP_FOLDER"])
        finally:
            local.dispose()
