import base64
from io import BytesIO
import unittest

from backend.models import UsuarioDB
from backend.tests import test_operations as fixtures
from modelos import db


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a9l8AAAAASUVORK5CYII=")


class ProfileTests(unittest.TestCase):
    setUp = fixtures.OperationsTests.setUp
    tearDown = fixtures.OperationsTests.tearDown
    login = fixtures.OperationsTests.login
    employee = fixtures.OperationsTests.employee

    def customer(self, email="cliente@example.com"):
        client = self.app.test_client()
        response = client.post("/api/auth/register", json={
            "nombre": "Cliente", "email": email, "password": "clave-cliente-123",
        })
        self.assertEqual(response.status_code, 201)
        return client

    def test_profile_edits_are_own_account_only_and_require_confirmation(self):
        client = self.customer()
        other = self.customer("otro@example.com")
        self.assertEqual(self.app.test_client().get("/api/profile").status_code, 401)
        self.assertEqual(self.app.test_client().patch("/api/profile", json={}).status_code, 401)
        self.assertEqual(client.patch("/api/profile", json={"nombre": "Cambiar"}).status_code, 400)
        result = client.patch("/api/profile", json={
            "nombre": "Nombre nuevo", "confirmar_cambios": True,
            "id": other.get("/api/profile").get_json()["user"]["id"], "rol": "admin",
        })
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.get_json()["user"]["nombre"], "Nombre nuevo")
        self.assertEqual(result.get_json()["user"]["rol"], "cliente")
        self.assertEqual(other.get("/api/profile").get_json()["user"]["nombre"], "Cliente")
        self.assertNotIn("password_hash", result.get_json()["user"])

    def test_credentials_change_retains_current_session_and_revokes_others(self):
        client = self.customer()
        old_session = self.app.test_client()
        self.assertEqual(self.login(old_session, "cliente@example.com", "clave-cliente-123").status_code, 200)
        values = {
            "email": " CLIENTE.NUEVO@EXAMPLE.COM ", "nombre": "Cliente Nuevo",
            "password_nueva": "clave-cambiada-456", "password_confirmacion": "clave-cambiada-456",
            "confirmar_cambios": True,
        }
        self.assertEqual(client.patch("/api/profile", json={**values, "password_actual": "incorrecta"}).status_code, 403)
        self.assertEqual(client.get("/api/profile").get_json()["user"]["email"], "cliente@example.com")
        response = client.patch("/api/profile", json={**values, "password_actual": "clave-cliente-123"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(client.get("/api/auth/me").get_json()["user"]["email"], "cliente.nuevo@example.com")
        self.assertEqual(old_session.get("/api/profile").status_code, 401)
        fresh = self.app.test_client()
        self.assertEqual(self.login(fresh, "cliente@example.com", "clave-cliente-123").status_code, 401)
        self.assertEqual(self.login(fresh, "cliente.nuevo@example.com", "clave-cambiada-456").status_code, 200)

    def test_duplicate_email_and_invalid_password_never_partially_update(self):
        client = self.customer()
        self.customer("ocupado@example.com")
        values = {"nombre": "No guardar", "email": "OCUPADO@example.com", "password_actual": "clave-cliente-123",
                  "confirmar_cambios": True}
        self.assertEqual(client.patch("/api/profile", json=values).status_code, 409)
        self.assertEqual(client.get("/api/profile").get_json()["user"]["nombre"], "Cliente")
        worker, _ = self.employee("cocina")
        values = {"password_nueva": "corta123", "password_confirmacion": "corta123",
                  "password_actual": "clave-personal-123", "confirmar_cambios": True}
        self.assertEqual(worker.patch("/api/profile", json=values).status_code, 400)
        self.assertEqual(worker.patch("/api/profile", json={**values, "password_nueva": "clave-valida-456"}).status_code, 400)

    def test_photo_roundtrip_rejection_removal_and_csrf(self):
        client = self.customer()
        response = client.patch("/api/profile", data={
            "nombre": "Con Foto", "confirmar_cambios": "true", "foto": (BytesIO(PNG), "avatar.png"),
        })
        self.assertEqual(response.status_code, 200, response.get_json())
        url = response.get_json()["user"]["foto_perfil"]
        self.assertTrue(url.startswith("/api/uploads/perfil-"))
        self.assertEqual(client.get(url).data, PNG)
        self.assertEqual(client.get("/api/auth/me").get_json()["user"]["foto_perfil"], url)
        for content in (b"<html>archivo invalido</html>", b"x" * (2 * 1024 * 1024 + 1)):
            response = client.patch("/api/profile", data={
                "nombre": "No guardar", "confirmar_cambios": "true", "foto": (BytesIO(content), "falsa.png"),
            })
            self.assertEqual(response.status_code, 400)
            self.assertEqual(client.get("/api/profile").get_json()["user"]["nombre"], "Con Foto")
        self.assertEqual(client.patch("/api/profile", json={"quitar_foto": True, "confirmar_cambios": True}).status_code, 200)
        self.assertEqual(client.get("/api/profile").get_json()["user"]["foto_perfil"], "")
        self.app.config["CSRF_ENABLED"] = True
        self.assertEqual(client.patch("/api/profile", json={"nombre": "Fallo CSRF", "confirmar_cambios": True}).status_code, 403)
        token = client.get("/api/auth/csrf").get_json()["csrf_token"]
        self.assertEqual(client.patch("/api/profile", headers={"X-CSRF-Token": token},
                                      json={"nombre": "CSRF válido", "confirmar_cambios": True}).status_code, 200)
