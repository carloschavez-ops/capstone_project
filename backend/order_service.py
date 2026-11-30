"""HU06 y HU09: transición, consumo, reversión y cobro en una transacción."""
import re
from datetime import datetime, timezone
from backend.inventory import begin_write, consume_order, reverse_order
from backend.inventory_models import PagoDB
from backend.models import PedidoDB, UsuarioDB
from backend.permissions import current_user
from modelos import db

TRANSITIONS = {"recibido": "en_preparacion", "en_preparacion": "listo", "listo": "entregado", "en_camino": "entregado", "entregado": "pagado"}


def transition_order(code, state, reason="", *, table_only=False, courier_name=None, courier_phone=None, courier_id=None, driver_id=None):
    begin_write()
    order = PedidoDB.query.filter_by(codigo=code).populate_existing().first()
    if order is None:
        raise LookupError("No se encontró ese pedido.")
    if driver_id is not None and (order.tipo_entrega != "delivery" or order.repartidor_id != driver_id):
        raise LookupError("No se encontró esa entrega asignada.")
    if table_only and (order.tipo_entrega != "comer_local" or not (order.numero_mesa or "").strip()):
        raise LookupError("No se encontró esa comanda de mesa.")
    if state == order.estado:
        return order
    if state == "anulado":
        if order.estado not in {"recibido", "en_preparacion", "listo"}:
            raise ValueError("Solo se anulan pedidos anteriores a la entrega y al cobro.")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
            raise ValueError("Indica el motivo de anulación (máximo 500 caracteres).")
        reverse_order(order)
        order.motivo_anulacion = reason.strip()
        order.anulado_en = datetime.now(timezone.utc)
        if order.stock_estado == "legacy":
            order.problema_preparacion = "Pedido histórico: conciliar manualmente los descuentos anteriores a esta versión."
    else:
        next_state = "en_camino" if order.tipo_entrega == "delivery" and order.estado == "listo" else TRANSITIONS.get(order.estado)
        if next_state is None or next_state != state:
            raise ValueError("El pedido debe avanzar al siguiente estado disponible.")
    if state == "en_camino":
        if order.tipo_entrega != "delivery":
            raise ValueError("Solo los pedidos por delivery pueden salir a reparto.")
        if courier_id is not None:
            if type(courier_id) is not int:
                raise ValueError("Selecciona una cuenta de repartidor válida.")
            driver = db.session.get(UsuarioDB, courier_id)
            if driver is None or driver.rol != "repartidor" or not driver.activo:
                raise ValueError("El repartidor seleccionado no está disponible.")
            order.repartidor_id = driver.id
            courier_name = driver.nombre
        if not isinstance(courier_name, str) or not 2 <= len(courier_name.strip()) <= 120:
            raise ValueError("Indica el nombre del repartidor (entre 2 y 120 caracteres).")
        if (not isinstance(courier_phone, str) or len(courier_phone.strip()) > 30
                or not re.fullmatch(r"\+?[0-9 ()-]{7,30}", courier_phone.strip())
                or not 7 <= len(re.sub(r"\D", "", courier_phone)) <= 15):
            raise ValueError("Indica un teléfono válido del repartidor (entre 7 y 15 dígitos).")
        order.repartidor_nombre = courier_name.strip()
        order.repartidor_telefono = courier_phone.strip()
    now = datetime.now(timezone.utc)
    if state == "en_preparacion":
        consume_order(order)
        order.preparacion_inicio_en = now
        order.problema_preparacion = ""
    elif state == "listo":
        order.listo_en = now
    elif state == "en_camino":
        order.despachado_en = now
    elif state == "entregado":
        order.entregado_en = now
    elif state == "pagado":
        order.pagado_en = now
        actor = current_user()
        db.session.add(PagoDB(pedido_id=order.id, importe=order.total, metodo=order.metodo_pago, registrado_en=now, usuario_id=actor.id if actor else None))
    if state in {"entregado", "pagado", "anulado"}:
        from backend.delivery_gps import clear_location
        clear_location(order)
    order.estado = state
    db.session.commit()
    return order
