import json
import unittest

from backend.tests import test_operations as fixtures
from backend.models import InventarioDB, PedidoDB, UsuarioDB
from backend.inventory_models import MovimientoStockDB
from modelos import db


class WaiterCheckoutTests(unittest.TestCase):
    setUp = fixtures.OperationsTests.setUp
    tearDown = fixtures.OperationsTests.tearDown
    login = fixtures.OperationsTests.login
    employee = fixtures.OperationsTests.employee

    def test_waiter_attribution_is_server_owned_and_hidden_from_customer_data(self):
        waiter, employee = self.employee("mesero")
        payload = {
            "cliente": {"nombre": "Cliente Mesa", "telefono": "999111222", "tipo_entrega": "comer_local",
                        "numero_mesa": "5", "dni_ruc": "12345678"},
            "items": [{"menu_item_id": "pan-ajo", "cantidad": 1}],
            "metodo_pago": "efectivo", "paga_con": 100,
            "mesero_nombre": "Suplantado", "mesero_id": 9999,
        }
        response = waiter.post("/api/orders", json=payload)
        self.assertEqual(response.status_code, 201, response.get_json())
        receipt = response.get_json()["pedido"]
        code = receipt["codigo"]
        self.assertEqual(receipt["cliente"], "Cliente Mesa")
        self.assertNotIn("mesero_nombre", receipt)
        self.assertNotIn("mesero_id", receipt)
        self.assertNotIn("mesero_nombre", waiter.get(f"/api/orders/{code}").get_json()["pedido"])
        internal = next(order for order in self.client.get("/api/admin/orders").get_json()["pedidos"] if order["codigo"] == code)
        self.assertEqual(internal["mesero_nombre"], employee["nombre"])
        self.assertEqual(internal["mesero_id"], employee["id"])
        with self.app.app_context():
            user = db.session.get(UsuarioDB, employee["id"])
            user.nombre = "Nombre actualizado"
            db.session.commit()
            order = PedidoDB.query.filter_by(codigo=code).one()
            self.assertEqual(order.mesero_nombre, employee["nombre"])
            self.assertEqual(order.canal, "mesero")
        payload["cliente"]["tipo_entrega"] = "retiro_local"
        self.assertEqual(waiter.post("/api/orders", json=payload).status_code, 400)
        response = self.client.post("/api/orders", json=payload)
        self.assertEqual(response.status_code, 201)
        with self.app.app_context():
            order = PedidoDB.query.filter_by(codigo=response.get_json()["pedido"]["codigo"]).one()
            self.assertIsNone(order.mesero_id)
            self.assertEqual(order.mesero_nombre, "")

    def test_cashier_cancellation_requires_confirmation_and_restores_stock_once(self):
        cashier, _ = self.employee("caja")
        waiter, _ = self.employee("mesero")
        response = self.client.post("/api/orders", json={
            "cliente": {"nombre": "Cliente", "telefono": "999111222", "tipo_entrega": "retiro_local"},
            "items": [{"menu_item_id": "pan-ajo", "cantidad": 2}],
            "metodo_pago": "efectivo", "paga_con": 100,
        })
        self.assertEqual(response.status_code, 201)
        code = response.get_json()["pedido"]["codigo"]
        endpoint = f"/api/admin/orders/{code}"
        with self.app.app_context():
            order = PedidoDB.query.filter_by(codigo=code).one()
            ids = [part["insumo_id"] for part in json.loads(order.plan_consumo_json)]
            before = {stock.item_id: stock.cantidad for stock in InventarioDB.query.filter(InventarioDB.item_id.in_(ids))}
            self.assertEqual(order.stock_estado, "pendiente")
            self.assertEqual(MovimientoStockDB.query.count(), 0)
        self.assertEqual(self.client.patch(endpoint, json={"estado": "en_preparacion"}).status_code, 200)
        values = {"estado": "anulado", "motivo": "Cliente pidió corregir el pedido"}
        self.assertEqual(cashier.patch(endpoint, json=values).status_code, 400)
        self.assertEqual(cashier.patch(endpoint, json={**values, "confirmar_anulacion": "true"}).status_code, 400)
        self.assertEqual(waiter.patch(endpoint, json={**values, "confirmar_anulacion": True}).status_code, 403)
        with self.app.app_context():
            self.assertEqual(PedidoDB.query.filter_by(codigo=code).one().estado, "en_preparacion")
            self.assertEqual(MovimientoStockDB.query.filter_by(tipo="reversion").count(), 0)
        self.assertEqual(cashier.patch(endpoint, json={**values, "confirmar_anulacion": True}).status_code, 200)
        self.assertEqual(cashier.patch(endpoint, json={**values, "confirmar_anulacion": True}).status_code, 200)
        with self.app.app_context():
            self.assertEqual(before, {stock.item_id: stock.cantidad for stock in InventarioDB.query.filter(InventarioDB.item_id.in_(ids))})
            self.assertEqual(MovimientoStockDB.query.filter_by(tipo="reversion").count(), len(ids))
            order = PedidoDB.query.filter_by(codigo=code).one()
            self.assertEqual((order.estado, order.stock_estado), ("anulado", "revertido"))
