"""Ubicación voluntaria de entregas asignadas. Solo se conserva la última posición."""
import math
import secrets
from datetime import datetime, timedelta, timezone

from flask import Blueprint, jsonify, request

from backend.database import begin_write
from backend.models import PedidoDB, UsuarioDB, utc_iso
from backend.operations import requires
from backend.permissions import current_user
from modelos import db

delivery_gps = Blueprint('delivery_gps', __name__, url_prefix='/api')
GPS_FRESH_SECONDS = 60


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def clear_location(order):
    order.gps_activo = False
    order.gps_sesion = None
    order.gps_usuario_version = None
    order.gps_secuencia = 0
    order.gps_latitud = None
    order.gps_longitud = None
    order.gps_precision = None
    order.gps_actualizado_en = None


def clear_driver_locations(user_id):
    begin_write()
    for order in PedidoDB.query.filter_by(repartidor_id=user_id, gps_activo=True).all():
        clear_location(order)
    db.session.commit()


def public_location(order):
    empty = {'estado': 'inactivo', 'actualizado_en': None}
    if order.estado != 'en_camino' or not order.gps_activo or not order.repartidor_id:
        return empty
    driver = db.session.get(UsuarioDB, order.repartidor_id)
    if not driver or not driver.activo or driver.rol != 'repartidor' or driver.session_version != order.gps_usuario_version:
        return empty
    updated = order.gps_actualizado_en
    if not updated or (datetime.now(timezone.utc) - utc(updated)).total_seconds() > GPS_FRESH_SECONDS:
        return {'estado': 'sin_senal', 'actualizado_en': utc_iso(updated)}
    return {'estado': 'compartiendo', 'actualizado_en': utc_iso(updated),
            'latitud': order.gps_latitud, 'longitud': order.gps_longitud, 'precision_m': order.gps_precision}


def assigned_order(code, *, active=False):
    user = current_user()
    order = PedidoDB.query.filter_by(codigo=code, repartidor_id=user.id, tipo_entrega='delivery').populate_existing().first()
    if order is None:
        raise LookupError('No se encontró esa entrega asignada.')
    if active and order.estado != 'en_camino':
        raise ValueError('Solo puedes compartir ubicación durante una entrega en camino.')
    return order


@delivery_gps.errorhandler(LookupError)
def missing(error):
    db.session.rollback()
    return jsonify({'error': str(error)}), 404


@delivery_gps.errorhandler(ValueError)
def invalid(error):
    db.session.rollback()
    return jsonify({'error': str(error)}), 400


@delivery_gps.get('/delivery/drivers')
@requires('pedidos.despachar')
def available_drivers():
    drivers = UsuarioDB.query.filter_by(rol='repartidor', activo=True).order_by(UsuarioDB.nombre, UsuarioDB.id).all()
    return jsonify({'repartidores': [{'id': user.id, 'nombre': user.nombre} for user in drivers]})


@delivery_gps.get('/repartidor/orders')
@requires('repartos.ver')
def driver_orders():
    query = PedidoDB.query.filter_by(repartidor_id=current_user().id, tipo_entrega='delivery')
    active = query.filter_by(estado='en_camino').order_by(PedidoDB.despachado_en, PedidoDB.id).all()
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).replace(tzinfo=None)
    closed = query.filter(PedidoDB.estado.in_(('entregado', 'pagado')), PedidoDB.entregado_en >= cutoff).order_by(PedidoDB.entregado_en.desc()).limit(20).all()
    def ticket(order):
        return {'codigo': order.codigo, 'cliente': order.cliente, 'telefono': order.telefono,
                'direccion': order.direccion, 'referencia': order.referencia, 'estado': order.estado,
                'items': [{'nombre': row['nombre'], 'cantidad': row['cantidad']} for row in order.to_dict()['items']],
                'despachado_en': utc_iso(order.despachado_en), 'total': order.total, 'metodo_pago': order.metodo_pago,
                'seguimiento_gps': public_location(order)}
    return jsonify({'pedidos': [ticket(order) for order in active],
                    'historial': [{'codigo': order.codigo, 'estado': order.estado, 'entregado_en': utc_iso(order.entregado_en)} for order in closed]})


@delivery_gps.post('/repartidor/orders/<code>/gps/start')
@requires('repartos.ubicacion')
def start_gps(code):
    values = request.get_json(silent=True) or {}
    if values.get('consentimiento') is not True:
        raise ValueError('Confirma que deseas compartir tu ubicación durante esta entrega.')
    begin_write()
    order = assigned_order(code, active=True)
    for previous in PedidoDB.query.filter_by(repartidor_id=current_user().id, gps_activo=True).all():
        clear_location(previous)
    order.gps_activo = True
    order.gps_sesion = secrets.token_urlsafe(24)
    order.gps_usuario_version = current_user().session_version
    db.session.commit()
    return jsonify({'sesion': order.gps_sesion, 'intervalo_segundos': 10})


def matching_session(order, values):
    token = values.get('sesion')
    return (order.gps_activo and isinstance(token, str) and token.isascii() and len(token) <= 64 and order.gps_sesion
            and secrets.compare_digest(order.gps_sesion, token)
            and order.gps_usuario_version == current_user().session_version)


@delivery_gps.post('/repartidor/orders/<code>/gps/location')
@requires('repartos.ubicacion')
def update_location(code):
    values = request.get_json(silent=True) or {}
    begin_write()
    order = assigned_order(code, active=True)
    if not matching_session(order, values):
        db.session.rollback()
        return jsonify({'error': 'El GPS se detuvo o se inició desde otra pestaña. Vuelve a activarlo si corresponde.'}), 409
    coordinates = []
    for key, low, high in [('latitud', -90, 90), ('longitud', -180, 180), ('precision_m', 0, 100000)]:
        number = values.get(key)
        if type(number) not in (int, float) or not low <= number <= high or not math.isfinite(number):
            raise ValueError('La ubicación o su precisión no son válidas.')
        coordinates.append(number)
    sequence = values.get('secuencia')
    if type(sequence) is not int or not 0 < sequence < 2147483647:
        raise ValueError('La secuencia de ubicación no es válida.')
    if sequence <= order.gps_secuencia:
        db.session.rollback()
        return jsonify({'error': 'Se descartó una ubicación anterior.'}), 409
    now = datetime.now(timezone.utc)
    if order.gps_actualizado_en and (now - utc(order.gps_actualizado_en)).total_seconds() < 5:
        db.session.rollback()
        response = jsonify({'error': 'Espera unos segundos antes de enviar otra ubicación.'})
        response.headers['Retry-After'] = '5'
        return response, 429
    order.gps_latitud, order.gps_longitud, order.gps_precision = coordinates
    order.gps_secuencia = sequence
    order.gps_actualizado_en = now
    db.session.commit()
    return jsonify({'actualizado_en': utc_iso(order.gps_actualizado_en)})


@delivery_gps.post('/repartidor/orders/<code>/gps/stop')
@requires('repartos.ubicacion')
def stop_gps(code):
    begin_write()
    order = assigned_order(code)
    if order.gps_activo and not matching_session(order, request.get_json(silent=True) or {}):
        db.session.rollback()
        return jsonify({'error': 'Otra pestaña controla el GPS de esta entrega.'}), 409
    clear_location(order)
    db.session.commit()
    return jsonify({'compartiendo': False})


@delivery_gps.post('/repartidor/orders/<code>/deliver')
@requires('repartos.entregar')
def deliver(code):
    from backend.order_service import transition_order
    order = transition_order(code, 'entregado', driver_id=current_user().id)
    return jsonify({'codigo': order.codigo, 'estado': order.estado})
