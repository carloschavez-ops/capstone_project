import base64
from io import BytesIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

from sqlalchemy import create_engine, inspect, select, text

from backend.app import create_app
from backend.backups import verify_backup
from backend.cloud_transfer import import_sqlite
from backend.database import configure_engine, database_url, engine_options
from backend.models import UsuarioDB
from backend.tests import test_operations as operations
from backend.tests import test_remaining_hu as remaining
from backend.uploads import ArchivoSubidoDB
from modelos import db


@unittest.skipUnless(os.environ.get("PIZZA_TEST_POSTGRES_URL"), "Requiere un PostgreSQL de pruebas.")
class PostgresTests(unittest.TestCase):
    login = operations.OperationsTests.login
    employee = operations.OperationsTests.employee
    order = operations.OperationsTests.order
    place = remaining.RemainingHuTests.place
    advance = remaining.RemainingHuTests.advance
    test_role_delivery = operations.OperationsTests.test_waiter_only_sees_and_delivers_ready_table_tickets
    test_cashier_and_kitchen_permissions = operations.OperationsTests.test_hu10_role_matrix_and_individual_accounts
    test_competing_stock = remaining.RemainingHuTests.test_hu09_competing_orders_cannot_overdraw_the_last_stock
    test_stock_reversal = remaining.RemainingHuTests.test_hu09_insufficient_stock_never_partial_and_reversal_is_once

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.uploads = self.root / "uploads"
        self.backups = self.root / "backups"
        self.base_url = database_url(os.environ["PIZZA_TEST_POSTGRES_URL"])
        self.database_name = "pizza_test_" + uuid.uuid4().hex
        control = create_engine(self.base_url, isolation_level="AUTOCOMMIT")
        with control.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{self.database_name}"'))
        control.dispose()
        self.url = self.base_url.set(database=self.database_name)
        self.environ = patch.dict(os.environ, {
            "DATABASE_URL": self.url.render_as_string(hide_password=False),
            "PIZZA_PRONTO_ENV": "local", "PIZZA_PRONTO_DATA_DIR": str(self.root),
            "PIZZA_PRONTO_ADMIN_PASSWORD": "Pruebas-Admin-2026!",
            "PIZZA_PRONTO_COCINA_PASSWORD": "Pruebas-Cocina-2026!",
            "PIZZA_PRONTO_CAJA_PASSWORD": "Pruebas-Caja-2026!",
            "PIZZA_PRONTO_MESERO_PASSWORD": "Pruebas-Mesero-2026!",
        })
        self.environ.start()
        self.config = {"TESTING": True, "CSRF_ENABLED": False, "UPLOAD_FOLDER": str(self.uploads),
                       "BACKUP_FOLDER": str(self.backups), "BOOTSTRAP_ADMIN_PASSWORD": "Pruebas-Admin-2026!",
                       "PREPARATION_START_DELAY_SECONDS": 3600}
        self.app = create_app(config=self.config)
        self.client = self.app.test_client()
        self.assertEqual(self.login().status_code, 200)

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.environ.stop()
        control = create_engine(self.base_url, isolation_level="AUTOCOMMIT")
        with control.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{self.database_name}" WITH (FORCE)'))
        control.dispose()
        self.temp.cleanup()

    def test_photo_persists_in_database_and_backup_recovers_it(self):
        content = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a9l8AAAAASUVORK5CYII=")
        result = self.client.patch("/api/profile", data={
            "confirmar_cambios": "true", "foto": (BytesIO(content), "foto.png"),
        })
        self.assertEqual(result.status_code, 200, result.get_json())
        url = result.get_json()["user"]["foto_perfil"]
        self.assertEqual(self.client.get(url).data, content)
        self.assertFalse(self.uploads.exists())
        with self.app.app_context():
            self.assertEqual(ArchivoSubidoDB.query.count(), 1)
            self.assertEqual({user.rol for user in UsuarioDB.query.all()}, {"admin", "cocina", "caja", "mesero"})
        result = self.client.post("/api/admin/backups")
        self.assertEqual(result.status_code, 201, result.get_json())
        archive = self.backups / result.get_json()["copia"]["archivo"]
        self.assertEqual(verify_backup(archive)["imagenes"], 1)
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.app = create_app(config=self.config)
        self.client = self.app.test_client()
        self.assertEqual(self.login().status_code, 200)
        self.assertEqual(self.client.get(url).data, content)

    def test_sqlite_import_preserves_credentials_and_resets_sequences(self):
        source_path = self.root / "source.db"
        local = create_app(f"sqlite:///{source_path.as_posix()}", self.config)
        source_client = local.test_client()
        self.assertEqual(source_client.post("/api/auth/register", json={
            "nombre": "Cliente trasladado", "email": "migrado@example.com", "password": "clave-migrada-123",
        }).status_code, 201)
        photo = b"\x89PNG\r\n\x1a\nfoto-de-prueba"
        response = source_client.patch("/api/profile", data={
            "confirmar_cambios": "true", "foto": (BytesIO(photo), "foto.png"),
        })
        self.assertEqual(response.status_code, 200)
        photo_url = response.get_json()["user"]["foto_perfil"]
        with local.app_context():
            expected = UsuarioDB.query.filter_by(email="migrado@example.com").one().password_hash
            db.session.remove()
            db.engine.dispose()
        with self.app.app_context():
            db.session.remove()
            db.metadata.drop_all(db.engine)
            image_path = self.uploads / photo_url.removeprefix("/api/uploads/")
            image_path.unlink()
            with self.assertRaisesRegex(ValueError, "Falta la imagen"):
                import_sqlite(source_path, db.engine, self.uploads)
            self.assertFalse(inspect(db.engine).has_table("usuarios"))
            image_path.write_bytes(photo)
            result = import_sqlite(source_path, db.engine, self.uploads)
            self.assertGreaterEqual(result["tablas"]["usuarios"], 2)
            self.assertEqual(result["imagenes"], 1)
            self.assertEqual(UsuarioDB.query.filter_by(email="migrado@example.com").one().password_hash, expected)
            db.session.remove()
            with self.assertRaisesRegex(ValueError, "ya contiene datos"):
                import_sqlite(source_path, db.engine, self.uploads)
        self.app = create_app(config=self.config)
        self.client = self.app.test_client()
        self.assertEqual(self.login(email="migrado@example.com", password="clave-migrada-123").status_code, 200)
        self.assertEqual(self.client.get(photo_url).data, photo)
        created = self.app.test_client().post("/api/auth/register", json={
            "nombre": "Nuevo", "email": "nuevo@example.com", "password": "nueva-clave-123",
        })
        self.assertEqual(created.status_code, 201)
        self.assertGreater(created.get_json()["user"]["id"], 2)

    def test_admin_password_maintenance_updates_the_remote_account(self):
        from backend.maintenance import set_postgres_admin_password
        with patch.dict(os.environ, {"PIZZA_PRONTO_ADMIN_PASSWORD": "Clave-Admin-Actualizada-2026!"}):
            self.assertTrue(set_postgres_admin_password()["administrador_actualizado"])
        self.assertEqual(self.client.get("/api/admin/staff").status_code, 401)
        self.assertEqual(self.login(password="Clave-Admin-Actualizada-2026!").status_code, 200)

    def test_rls_denies_direct_access_to_a_non_owner(self):
        role = "visitante_" + uuid.uuid4().hex
        with self.app.app_context(), db.engine.begin() as connection:
            connection.execute(text(f'CREATE ROLE "{role}" NOLOGIN NOSUPERUSER'))
            try:
                connection.execute(text(f'GRANT USAGE ON SCHEMA public TO "{role}"'))
                connection.execute(text(f'GRANT SELECT ON ALL TABLES IN SCHEMA public TO "{role}"'))
                connection.execute(text(f'SET LOCAL ROLE "{role}"'))
                self.assertEqual(connection.execute(text("SELECT COUNT(*) FROM usuarios")).scalar(), 0)
                connection.execute(text("RESET ROLE"))
                connection.execute(text(f'DROP OWNED BY "{role}"'))
            finally:
                connection.execute(text(f'DROP ROLE "{role}"'))


class DatabaseConfigurationTests(unittest.TestCase):
    def test_supabase_url_uses_psycopg_and_tls(self):
        url = database_url("postgresql://postgres.ref:clave%40con%23caracteres@aws-test.pooler.supabase.com:5432/postgres")
        self.assertEqual(url.drivername, "postgresql+psycopg")
        self.assertEqual(url.password, "clave@con#caracteres")
        self.assertEqual(url.query["sslmode"], "require")
        self.assertNotIn(url.password, str(url))

    def test_transaction_pooler_explains_session_requirement(self):
        with self.assertRaisesRegex(ValueError, "Session pooler"):
            database_url("postgresql://postgres.ref:clave@aws-test.pooler.supabase.com:6543/postgres")
