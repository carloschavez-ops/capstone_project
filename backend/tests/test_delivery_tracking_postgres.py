import os
import unittest

from sqlalchemy import text

from backend.app import create_app
from backend.models import PedidoDB
from backend.tests import test_delivery_tracking as delivery_cases
from backend.tests import test_postgres as postgres_fixtures
from modelos import db


@unittest.skipUnless(os.environ.get('PIZZA_TEST_POSTGRES_URL'), 'Requiere PostgreSQL de pruebas.')
class DeliveryTrackingPostgresTests(delivery_cases.DeliveryTrackingTests):
    setUp = postgres_fixtures.PostgresTests.setUp
    tearDown = postgres_fixtures.PostgresTests.tearDown

    def test_upgrade_existing_database_preserves_orders(self):
        code = self.place()['codigo']
        with self.app.app_context():
            db.session.remove()
            with db.engine.begin() as connection:
                for name in ('despachado_en', 'repartidor_nombre', 'repartidor_telefono'):
                    connection.execute(text(f'ALTER TABLE pedidos DROP COLUMN {name}'))
            db.engine.dispose()
        self.app = create_app(config=self.config)
        with self.app.app_context():
            row = PedidoDB.query.filter_by(codigo=code).one()
            self.assertEqual(row.estado, 'recibido')
            self.assertEqual(row.repartidor_nombre, '')
            self.assertIsNone(row.despachado_en)
            self.assertEqual(db.session.execute(text("SELECT data_type FROM information_schema.columns WHERE table_name='pedidos' AND column_name='despachado_en'")).scalar(), 'timestamp without time zone')
