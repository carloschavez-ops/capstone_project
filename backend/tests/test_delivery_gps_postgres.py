import os
import unittest
from sqlalchemy import inspect, text
from backend.app import create_app
from backend.models import PedidoDB
from backend.tests import test_delivery_gps as gps_cases
from backend.tests import test_postgres as postgres_fixtures
from modelos import db


@unittest.skipUnless(os.environ.get('PIZZA_TEST_POSTGRES_URL'), 'Requiere PostgreSQL de pruebas.')
class DeliveryGpsPostgresTests(gps_cases.DeliveryGpsTests):
    setUp = postgres_fixtures.PostgresTests.setUp
    tearDown = postgres_fixtures.PostgresTests.tearDown

    def test_upgrade_existing_database_adds_gps_without_losing_orders(self):
        code = self.place()['codigo']
        with self.app.app_context():
            db.session.remove()
            with db.engine.begin() as connection:
                for column in self.gps_columns:
                    connection.execute(text(f'ALTER TABLE pedidos DROP COLUMN {column}'))
            db.engine.dispose()
        self.app = create_app(config=self.config)
        with self.app.app_context():
            names = {column['name'] for column in inspect(db.engine).get_columns('pedidos')}
            self.assertTrue(set(self.gps_columns) <= names)
            row = PedidoDB.query.filter_by(codigo=code).one()
            self.assertEqual(row.estado, 'recibido')
            self.assertFalse(row.gps_activo)
