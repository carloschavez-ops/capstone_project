import json
import sqlite3
import unittest
from contextlib import closing

from sqlalchemy import DateTime, inspect
from sqlalchemy.dialects import postgresql

from backend.app import create_app
from backend.models import PedidoDB
from backend.inventory_models import MovimientoStockDB, PagoDB
from backend.operations_models import AuditoriaDB
from backend.tests import test_operations as fixtures
from modelos import db


class DeliveryTrackingTests(unittest.TestCase):
    setUp = fixtures.OperationsTests.setUp
    tearDown = fixtures.OperationsTests.tearDown
    login = fixtures.OperationsTests.login
    employee = fixtures.OperationsTests.employee

    courier = {'repartidor_nombre': 'Repartidor de prueba', 'repartidor_telefono': '+51 999 111 222'}

    def place(self, client=None, modality='delivery'):
        response = (client or self.client).post('/api/orders', json={
            'cliente': {'nombre': 'Cliente de prueba', 'telefono': '999222333', 'tipo_entrega': modality,
                        'direccion': 'Dirección de prueba 123', 'referencia': 'Frente al parque de prueba'},
            'items': [{'menu_item_id': 'pan-ajo', 'cantidad': 1}],
            'metodo_pago': 'efectivo', 'paga_con': 100,
            'repartidor_nombre': 'No confiar en el cliente', 'estado': 'en_camino',
        })
        self.assertEqual(response.status_code, 201, response.get_json())
        return response.get_json()['pedido']

    def advance(self, code, state, client=None, **values):
        return (client or self.client).patch(f'/api/admin/orders/{code}', json={'estado': state, **values})

    def ready(self, code):
        for state in ('en_preparacion', 'listo'):
            response = self.advance(code, state)
            self.assertEqual(response.status_code, 200, response.get_json())

    def test_delivery_dispatch_requires_courier_and_cannot_skip_departure(self):
        order = self.place()
        code = order['codigo']
        self.assertEqual(order['estado'], 'recibido')
        self.assertEqual(order['repartidor_nombre'], '')
        self.assertIsNone(order['despachado_en'])
        self.assertEqual(self.advance(code, 'en_camino', **self.courier).status_code, 400)
        self.ready(code)
        self.assertEqual(self.advance(code, 'entregado').status_code, 400)
        for values in ({}, {'repartidor_nombre': 'A'}, {**self.courier, 'repartidor_telefono': 'abc'},
                       {**self.courier, 'repartidor_telefono': []}, {**self.courier, 'repartidor_nombre': 123}):
            self.assertEqual(self.advance(code, 'en_camino', **values).status_code, 400)
        result = self.advance(code, 'en_camino', **self.courier)
        self.assertEqual(result.status_code, 200, result.get_json())
        departed = result.get_json()['pedido']
        self.assertEqual(departed['estado'], 'en_camino')
        self.assertTrue(departed['despachado_en'].endswith('+00:00'))
        self.assertEqual(departed['repartidor_nombre'], self.courier['repartidor_nombre'])
        repeat = self.advance(code, 'en_camino', repartidor_nombre='Otro', repartidor_telefono='999999999')
        self.assertEqual(repeat.get_json()['pedido']['despachado_en'], departed['despachado_en'])
        self.assertEqual(repeat.get_json()['pedido']['repartidor_nombre'], departed['repartidor_nombre'])
        self.assertEqual(self.advance(code, 'pagado').status_code, 400)
        self.assertEqual(self.advance(code, 'anulado', motivo='Prueba', confirmar_anulacion=True).status_code, 400)
        self.assertEqual(self.advance(code, 'entregado').status_code, 200)
        for _ in range(2):
            self.assertEqual(self.advance(code, 'pagado').status_code, 200)
        self.assertEqual(self.advance(code, None).status_code, 400)
        with self.app.app_context():
            row = PedidoDB.query.filter_by(codigo=code).one()
            self.assertLessEqual(row.listo_en, row.despachado_en)
            self.assertLessEqual(row.despachado_en, row.entregado_en)
            self.assertEqual(PagoDB.query.filter_by(pedido_id=row.id).count(), 1)
            self.assertEqual(MovimientoStockDB.query.filter_by(pedido_id=row.id, tipo='consumo').count(),
                             len(json.loads(row.plan_consumo_json)))
            self.assertEqual(MovimientoStockDB.query.filter_by(tipo='reversion').count(), 0)
            events = AuditoriaDB.query.filter_by(entidad='pedidos').all()
            self.assertTrue(any('despachado_en' in json.loads(event.cambios_json) for event in events))

    def test_dispatch_permissions_and_other_modalities(self):
        cashier, _ = self.employee('caja')
        kitchen, _ = self.employee('cocina')
        waiter, _ = self.employee('mesero')
        code = self.place()['codigo']
        self.ready(code)
        for actor in (kitchen, waiter, self.app.test_client()):
            self.assertIn(self.advance(code, 'en_camino', client=actor, **self.courier).status_code, (401, 403))
        self.assertEqual(self.advance(code, 'en_camino', client=cashier, **self.courier).status_code, 200)
        self.assertEqual(self.advance(code, 'entregado', client=cashier).status_code, 200)
        for modality in ('retiro_local',):
            code = self.place(modality=modality)['codigo']
            self.ready(code)
            self.assertEqual(self.advance(code, 'en_camino', **self.courier).status_code, 400)
            self.assertEqual(self.advance(code, 'entregado', client=cashier).status_code, 200)

    def test_registered_customer_sees_only_own_deliveries_and_can_relogin(self):
        owner = self.app.test_client()
        other = self.app.test_client()
        for client, email in ((owner, 'owner@prueba.test'), (other, 'other@prueba.test')):
            response = client.post('/api/auth/register', json={'nombre': 'Cliente', 'email': email, 'password': 'ClavePruebas123'})
            self.assertEqual(response.status_code, 201)
        code = self.place(owner)['codigo']
        self.place(owner, 'retiro_local')
        self.place(other)
        self.ready(code)
        self.advance(code, 'en_camino', **self.courier)
        listed = owner.get('/api/orders')
        self.assertEqual(listed.headers.get('Cache-Control'), 'no-store')
        self.assertEqual([order['codigo'] for order in listed.get_json()['pedidos']], [code])
        snapshot = owner.get(f'/api/orders/{code}').get_json()['pedido']
        self.assertEqual(snapshot['repartidor_telefono'], self.courier['repartidor_telefono'])
        self.assertNotIn('invitado_token', snapshot)
        self.assertNotIn('mesero_nombre', snapshot)
        self.assertEqual(other.get(f'/api/orders/{code}').status_code, 404)
        self.assertEqual(self.advance(code, 'entregado', client=owner).status_code, 403)
        owner.post('/api/auth/logout')
        self.assertEqual(owner.get('/api/orders').status_code, 401)
        self.login(owner, 'owner@prueba.test', 'ClavePruebas123')
        self.assertEqual(owner.get('/api/orders').get_json()['pedidos'][0]['codigo'], code)

    def test_guest_tracking_is_private_to_active_session(self):
        guests = [self.app.test_client(), self.app.test_client()]
        for guest in guests:
            response = guest.post('/api/auth/guest', json={'cliente': {'nombre': 'Invitado', 'telefono': '999111222',
                                                                    'tipo_entrega': 'delivery', 'direccion': 'Prueba 123', 'referencia': 'Frente al parque'}})
            self.assertEqual(response.status_code, 200)
        code = self.place(guests[0])['codigo']
        self.assertEqual(guests[0].get('/api/orders').get_json()['pedidos'][0]['codigo'], code)
        self.assertEqual(guests[1].get('/api/orders').get_json()['pedidos'], [])
        self.assertEqual(guests[1].get(f'/api/orders/{code}').status_code, 404)
        guests[0].post('/api/auth/logout')
        self.assertEqual(guests[0].get(f'/api/orders/{code}').status_code, 401)

    def test_upgrade_existing_database_preserves_orders(self):
        code = self.place()['codigo']
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        with closing(sqlite3.connect(self.database)) as connection:
            for name in ('despachado_en', 'repartidor_nombre', 'repartidor_telefono'):
                connection.execute(f'ALTER TABLE pedidos DROP COLUMN {name}')
        self.app = create_app(f'sqlite:///{self.database.as_posix()}', {
            'TESTING': True, 'CSRF_ENABLED': False, 'UPLOAD_FOLDER': str(self.uploads), 'BACKUP_FOLDER': str(self.backups)})
        with self.app.app_context():
            names = {column['name'] for column in inspect(db.engine).get_columns('pedidos')}
            self.assertTrue({'despachado_en', 'repartidor_nombre', 'repartidor_telefono'} <= names)
            row = PedidoDB.query.filter_by(codigo=code).one()
            self.assertEqual(row.estado, 'recibido')
            self.assertEqual(row.repartidor_nombre, '')
            self.assertIsNone(row.despachado_en)
        self.assertEqual(DateTime().compile(dialect=postgresql.dialect()), 'TIMESTAMP WITHOUT TIME ZONE')
