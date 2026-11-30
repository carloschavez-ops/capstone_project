import json
import sqlite3
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone

from sqlalchemy import inspect

from backend.app import create_app
from backend.models import PedidoDB
from backend.operations_models import AuditoriaDB
from backend.tests import test_delivery_tracking as delivery_cases
from backend.tests import test_operations as fixtures
from modelos import db


class DeliveryGpsTests(unittest.TestCase):
    tearDown = fixtures.OperationsTests.tearDown
    login = fixtures.OperationsTests.login
    employee = fixtures.OperationsTests.employee
    place = delivery_cases.DeliveryTrackingTests.place
    advance = delivery_cases.DeliveryTrackingTests.advance
    ready = delivery_cases.DeliveryTrackingTests.ready
    gps_columns = ('repartidor_id', 'gps_activo', 'gps_sesion', 'gps_usuario_version', 'gps_secuencia',
                   'gps_latitud', 'gps_longitud', 'gps_precision', 'gps_actualizado_en')

    def setUp(self):
        fixtures.OperationsTests.setUp(self)
        self.app.config['PREPARATION_START_DELAY_SECONDS'] = 3600

    def dispatch(self, owner=None):
        driver, person = self.employee('repartidor')
        code = self.place(owner)['codigo']
        self.ready(code)
        result = self.advance(code, 'en_camino', repartidor_id=person['id'], repartidor_nombre='Nombre suplantado', repartidor_telefono='999222333')
        self.assertEqual(result.status_code, 200, result.get_json())
        self.assertEqual(result.get_json()['pedido']['repartidor_nombre'], person['nombre'])
        return driver, person, code

    def start(self, driver, code):
        response = driver.post(f'/api/repartidor/orders/{code}/gps/start', json={'consentimiento': True})
        self.assertEqual(response.status_code, 200, response.get_json())
        return response.get_json()['sesion']

    def position(self, driver, code, token, **changes):
        values = {'sesion': token, 'secuencia': 1, 'latitud': -7.12345678, 'longitud': -78.54321098, 'precision_m': 12.5}
        values.update(changes)
        return driver.post(f'/api/repartidor/orders/{code}/gps/location', json=values)

    def test_only_assigned_driver_can_list_locate_and_deliver(self):
        driver, person, code = self.dispatch()
        anonymous = self.app.test_client()
        cashier, _ = self.employee('caja')
        kitchen, _ = self.employee('cocina')
        waiter, _ = self.employee('mesero')
        second = self.client.post('/api/admin/staff', json={'nombre': 'Otro', 'email': 'otro@prueba.test', 'password': 'ClaveRepartidor123', 'rol': 'repartidor'})
        self.assertEqual(second.status_code, 201)
        other = self.app.test_client()
        self.login(other, 'otro@prueba.test', 'ClaveRepartidor123')
        self.assertEqual(other.get('/api/repartidor/orders').get_json()['pedidos'], [])
        self.assertEqual(other.post(f'/api/repartidor/orders/{code}/deliver', json={}).status_code, 404)
        self.assertEqual(other.post(f'/api/repartidor/orders/{code}/gps/start', json={'consentimiento': True}).status_code, 404)
        for actor in (anonymous, cashier, kitchen, waiter, self.client):
            self.assertIn(actor.get('/api/repartidor/orders').status_code, (401, 403))
            self.assertIn(actor.post(f'/api/repartidor/orders/{code}/deliver', json={}).status_code, (401, 403))
        listing = driver.get('/api/repartidor/orders').get_json()['pedidos']
        self.assertEqual([row['codigo'] for row in listing], [code])
        self.assertNotIn('dni_ruc', listing[0])
        self.assertNotIn('invitado_token', listing[0])
        self.assertEqual(self.place_forbidden(driver).status_code, 403)
        for path in ('/api/admin/orders', '/api/admin/staff', '/api/delivery/drivers'):
            self.assertEqual(driver.get(path).status_code, 403)
        self.assertTrue(any(row['id'] == person['id'] for row in cashier.get('/api/delivery/drivers').get_json()['repartidores']))

    def place_forbidden(self, client):
        return client.post('/api/orders', json={})

    def test_explicit_consent_and_valid_coordinates_are_required(self):
        driver, _, code = self.dispatch()
        for value in ({}, {'consentimiento': False}, {'consentimiento': 'true'}):
            self.assertEqual(driver.post(f'/api/repartidor/orders/{code}/gps/start', json=value).status_code, 400)
        token = self.start(driver, code)
        self.assertEqual(self.position(driver, code, 'sesión-inválida').status_code, 409)
        for values in ({'latitud': True}, {'latitud': 91}, {'latitud': 10 ** 500}, {'longitud': -181}, {'latitud': float('nan')},
                       {'longitud': None}, {'precision_m': -1}, {'precision_m': '12'}, {'secuencia': True}, {'secuencia': 0}):
            self.assertEqual(self.position(driver, code, token, **values).status_code, 400)
        with self.app.app_context():
            self.assertIsNone(PedidoDB.query.filter_by(codigo=code).one().gps_latitud)
        self.assertEqual(self.position(driver, code, token).status_code, 200)
        self.assertEqual(self.position(driver, code, token).status_code, 409)
        self.assertEqual(self.position(driver, code, token, secuencia=2).status_code, 429)

    def test_customer_location_is_private_fresh_and_excludes_control_token(self):
        owner = self.app.test_client()
        self.assertEqual(owner.post('/api/auth/register', json={'nombre': 'Cliente', 'email': 'gps@prueba.test', 'password': 'ClaveCliente123'}).status_code, 201)
        driver, _, code = self.dispatch(owner)
        token = self.start(driver, code)
        self.position(driver, code, token)
        response = owner.get(f'/api/orders/{code}')
        snapshot = response.get_json()['pedido']
        self.assertEqual(snapshot['seguimiento_gps']['estado'], 'compartiendo')
        self.assertAlmostEqual(snapshot['seguimiento_gps']['latitud'], -7.12345678)
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        for secret in ('gps_sesion', 'gps_usuario_version', 'gps_latitud', 'repartidor_id', 'invitado_token'):
            self.assertNotIn(secret, snapshot)
        self.assertEqual(self.app.test_client().get(f'/api/orders/{code}').status_code, 401)
        other = self.app.test_client()
        other.post('/api/auth/register', json={'nombre': 'Otro', 'email': 'otrocliente@prueba.test', 'password': 'ClaveCliente123'})
        self.assertEqual(other.get(f'/api/orders/{code}').status_code, 404)
        self.assertEqual(other.get('/api/orders').get_json()['pedidos'], [])
        with self.app.app_context():
            row = PedidoDB.query.filter_by(codigo=code).one()
            row.gps_actualizado_en = datetime.now(timezone.utc) - timedelta(seconds=61)
            db.session.commit()
            history = ' '.join(event.cambios_json for event in AuditoriaDB.query.all())
            self.assertNotIn('-7.12345678', history)
            self.assertNotIn(token, history)
        stale = owner.get(f'/api/orders/{code}').get_json()['pedido']['seguimiento_gps']
        self.assertEqual(stale['estado'], 'sin_senal')
        self.assertNotIn('latitud', stale)

    def test_stop_and_restarting_reject_late_updates_and_old_tabs(self):
        driver, _, code = self.dispatch()
        first = self.start(driver, code)
        self.position(driver, code, first)
        second = self.start(driver, code)
        self.assertNotEqual(first, second)
        self.assertEqual(self.position(driver, code, first, secuencia=2).status_code, 409)
        self.assertEqual(driver.post(f'/api/repartidor/orders/{code}/gps/stop', json={'sesion': first}).status_code, 409)
        self.assertEqual(self.position(driver, code, second).status_code, 200)
        self.assertEqual(driver.post(f'/api/repartidor/orders/{code}/gps/stop', json={'sesion': second}).status_code, 200)
        self.assertEqual(self.position(driver, code, second, secuencia=2).status_code, 409)
        self.assert_cleared(code)

    def assert_cleared(self, code):
        with self.app.app_context():
            row = PedidoDB.query.filter_by(codigo=code).one()
            self.assertFalse(row.gps_activo)
            for name in ('gps_sesion', 'gps_latitud', 'gps_longitud', 'gps_precision', 'gps_actualizado_en'):
                self.assertIsNone(getattr(row, name))

    def test_driver_delivery_stops_gps_and_cannot_register_payment(self):
        driver, _, code = self.dispatch()
        token = self.start(driver, code)
        self.position(driver, code, token)
        for _ in range(2):
            response = driver.post(f'/api/repartidor/orders/{code}/deliver', json={})
            self.assertEqual(response.status_code, 200, response.get_json())
        self.assert_cleared(code)
        self.assertEqual(driver.post(f'/api/repartidor/orders/{code}/gps/start', json={'consentimiento': True}).status_code, 400)
        self.assertEqual(self.advance(code, 'pagado', client=driver).status_code, 403)
        history = driver.get('/api/repartidor/orders').get_json()
        self.assertEqual(history['pedidos'], [])
        self.assertEqual(history['historial'][0]['codigo'], code)
        self.assertNotIn('direccion', history['historial'][0])
        cashier, _ = self.employee('caja')
        self.assertEqual(self.advance(code, 'pagado', client=cashier).status_code, 200)

    def test_cashier_delivery_logout_and_disabled_account_stop_location(self):
        driver, person, code = self.dispatch()
        token = self.start(driver, code)
        self.position(driver, code, token)
        driver.post('/api/auth/logout')
        self.assert_cleared(code)
        self.login(driver, 'repartidor@example.com', 'clave-personal-123')
        token = self.start(driver, code)
        self.position(driver, code, token)
        response = self.client.patch(f'/api/admin/staff/{person["id"]}', json={'activo': False})
        self.assertEqual(response.status_code, 200)
        self.assert_cleared(code)
        self.assertEqual(self.position(driver, code, token, secuencia=2).status_code, 401)
        self.client.patch(f'/api/admin/staff/{person["id"]}', json={'activo': True})
        self.login(driver, 'repartidor@example.com', 'clave-personal-123')
        token = self.start(driver, code)
        self.position(driver, code, token)
        cashier, _ = self.employee('caja')
        self.assertEqual(self.advance(code, 'entregado', client=cashier).status_code, 200)
        self.assert_cleared(code)

    def test_assignment_requires_active_driver_and_gps_moves_only_one_order(self):
        driver, person, first = self.dispatch()
        code = self.place()['codigo']; self.ready(code)
        for identifier in ('1', True, 999999):
            self.assertEqual(self.advance(code, 'en_camino', repartidor_id=identifier, repartidor_telefono='999111222').status_code, 400)
        first_token = self.start(driver, first)
        self.position(driver, first, first_token)
        self.assertEqual(self.advance(code, 'en_camino', repartidor_id=person['id'], repartidor_telefono='999111222').status_code, 200)
        self.start(driver, code)
        self.assert_cleared(first)
        self.assertEqual(self.position(driver, first, first_token, secuencia=2).status_code, 409)

    def test_upgrade_existing_database_adds_gps_without_losing_orders(self):
        code = self.place()['codigo']
        with self.app.app_context():
            db.session.remove(); db.engine.dispose()
        with closing(sqlite3.connect(self.database)) as connection:
            for column in self.gps_columns:
                connection.execute(f'ALTER TABLE pedidos DROP COLUMN {column}')
        self.app = create_app(f'sqlite:///{self.database.as_posix()}', {'TESTING': True, 'CSRF_ENABLED': False,
            'UPLOAD_FOLDER': str(self.uploads), 'BACKUP_FOLDER': str(self.backups)})
        with self.app.app_context():
            names = {column['name'] for column in inspect(db.engine).get_columns('pedidos')}
            self.assertTrue(set(self.gps_columns) <= names)
            row = PedidoDB.query.filter_by(codigo=code).one()
            self.assertEqual(row.estado, 'recibido')
            self.assertIsNone(row.repartidor_id)
            self.assertFalse(row.gps_activo)
