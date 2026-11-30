"""Conexión y exclusión transaccional para SQLite y PostgreSQL."""

import os
from contextlib import contextmanager

from flask import request
from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from modelos import db


WRITE_LOCK = 734109201
STARTUP_LOCK = 734109202


def database_url(value):
    """Acepta la cadena de Supabase y selecciona el controlador Psycopg 3."""
    try:
        url = make_url(value)
    except ArgumentError:
        raise ValueError("DATABASE_URL debe ser una cadena de conexión PostgreSQL válida.") from None
    if url.drivername in {"postgres", "postgresql", "postgresql+psycopg2"}:
        url = url.set(drivername="postgresql+psycopg")
    if url.get_backend_name() == "postgresql":
        if url.host and url.host.endswith((".pooler.supabase.com", ".supabase.co")) and url.port == 6543:
            raise ValueError("Usa la conexión Session pooler de Supabase, en el puerto 5432.")
        query = dict(url.query)
        if url.host not in {"localhost", "127.0.0.1", "::1"}:
            if query.get("sslmode") not in {"require", "verify-ca", "verify-full"}:
                query["sslmode"] = "require"
        url = url.set(query=query)
    return url


def configured_database(explicit=None, fallback=None):
    value = explicit or os.environ.get("DATABASE_URL", "").strip()
    if not value:
        if os.environ.get("RENDER") == "true" and not explicit:
            raise RuntimeError("Configura DATABASE_URL con la conexión PostgreSQL de Supabase en Render.")
        value = fallback
    if not value:
        raise ValueError("Configura DATABASE_URL con la conexión PostgreSQL de Supabase.")
    return database_url(value)


def engine_options(url):
    if url.get_backend_name() == "postgresql":
        return {"pool_pre_ping": True, "pool_size": 5, "max_overflow": 0,
                "pool_recycle": 1800, "connect_args": {"connect_timeout": 15, "prepare_threshold": None}}
    return {}


def configure_engine(engine):
    if engine.dialect.name != "postgresql":
        return

    @event.listens_for(engine, "connect")
    def use_utc(connection, record):
        previous = connection.autocommit
        connection.autocommit = True
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET TIME ZONE 'UTC'")
        finally:
            connection.autocommit = previous


def begin_write():
    connection = db.session.connection()
    if connection.dialect.name == "sqlite" and not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
    elif connection.dialect.name == "postgresql":
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": WRITE_LOCK})


@contextmanager
def startup_lock():
    if db.engine.dialect.name != "postgresql":
        yield
        return
    # La conexión de sesión permanece reservada mientras se crean tablas y semillas.
    with db.engine.connect() as connection:
        connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": STARTUP_LOCK})
        connection.commit()
        try:
            yield
        finally:
            connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": STARTUP_LOCK})
            connection.commit()


def protect_database_api():
    """Los datos se consultan con los permisos de Flask desde el backend."""
    if db.engine.dialect.name == "postgresql":
        with db.engine.begin() as connection:
            protect_tables(connection)


def protect_tables(connection):
    if connection.dialect.name == "postgresql":
        quote = connection.dialect.identifier_preparer.quote
        for table in db.metadata.sorted_tables:
            connection.execute(text(f"ALTER TABLE {quote(table.name)} ENABLE ROW LEVEL SECURITY"))


def install_database_lock(app):
    @app.before_request
    def serialize_postgres_changes():
        if request.path.startswith("/api/") and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            if db.engine.dialect.name == "postgresql":
                begin_write()
