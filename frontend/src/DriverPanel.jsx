import { useEffect, useState } from 'react'
import { LogOut, MapPin, Phone, RefreshCw, Truck } from 'lucide-react'
import { apiJson } from './api.js'
import { ProfileButton } from './ProfilePanel.jsx'
import useDeliveryGps from './useDeliveryGps.js'
import brandLogo from './assets/logo-pala.png'
import './driver-panel.css'

const date = (value) => new Intl.DateTimeFormat('es-PE', { dateStyle: 'short', timeStyle: 'short', timeZone: 'America/Lima' }).format(new Date(value))

export default function DriverPanel({ user, onProfile, onLogout }) {
  const [orders, setOrders] = useState(null)
  const [history, setHistory] = useState([])
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [updating, setUpdating] = useState('')
  const gps = useDeliveryGps()
  const requested = new URLSearchParams(window.location.search).get('reparto')
  useEffect(() => {
    const controller = new AbortController()
    let timer
    async function load() {
      try {
        const result = await apiJson('/api/repartidor/orders', { signal: controller.signal, cache: 'no-store' })
        if (controller.signal.aborted) return
        setOrders(result.pedidos); setHistory(result.historial); setError('')
      } catch (failure) { if (!controller.signal.aborted) setError(failure.message) }
      if (!controller.signal.aborted) timer = window.setTimeout(load, 10000)
    }
    load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [refresh])
  useEffect(() => {
    if (orders && gps.tracking && !orders.some((order) => order.codigo === gps.tracking.code)) void gps.stop('La entrega finalizó o ya no está asignada a tu cuenta. GPS detenido.')
  }, [orders, gps.tracking, gps.stop])

  async function deliver(order) {
    if (!window.confirm(`¿Confirmas que entregaste el pedido ${order.codigo} a ${order.cliente}? Se detendrá el GPS.`)) return
    setUpdating(order.codigo); setError('')
    try {
      await apiJson(`/api/repartidor/orders/${encodeURIComponent(order.codigo)}/deliver`, { method: 'POST', body: {} })
      if (gps.tracking?.code === order.codigo) await gps.stop()
      setNotice(`Pedido ${order.codigo} entregado.`); setRefresh((value) => value + 1)
    } catch (failure) { setError(failure.message) } finally { setUpdating('') }
  }

  return <div className="driver-page">
    <header className="driver-header"><a className="brand" href="/" aria-label="Pizza Pronto Italiana"><img className="brand-logo" src={brandLogo} alt="" /><span>Pizza Pronto Italiana</span></a><div><ProfileButton user={user} onClick={async () => { await gps.stop(); onProfile() }} /><button className="logout-button" onClick={async () => { await gps.stop(); onLogout() }} aria-label="Cerrar sesión"><LogOut size={18} /><span>Salir</span></button></div></header>
    <main className="driver-main"><p className="eyebrow">REPARTOS · {user.nombre}</p><h1>Mis entregas<span>.</span></h1><p>Consulta tus pedidos asignados, comparte ubicación si lo deseas y confirma cada entrega.</p>
      <aside className="driver-gps-notice"><MapPin size={22} /><div><strong>Tú decides cuándo compartir tu ubicación.</strong><p>El cliente del pedido seleccionado verá la última posición del dispositivo. Solo se conserva la última posición y se elimina al detener el GPS o finalizar la entrega. Comparte un pedido a la vez.</p><p>Mantén esta página visible y la pantalla encendida. Si cambias de aplicación, bloqueas el celular o cierras la página, el seguimiento puede interrumpirse. Al ocultar la página se pausa; para reanudar pulsa Compartir mi ubicación.</p></div></aside>
      {gps.message && <p className="driver-message" role="status">{gps.message}</p>}{error && <p className="admin-error" role="alert">{error}</p>}{notice && <p className="admin-saved" role="status">{notice}</p>}
      <div className="driver-section-heading"><h2>En camino</h2><button className="orders-refresh" onClick={() => setRefresh((value) => value + 1)} aria-label="Actualizar entregas"><RefreshCw size={18} /></button></div>
      {orders === null && <p role="status">Cargando entregas…</p>}{orders?.length === 0 && <p>No tienes entregas asignadas en camino.</p>}
      {orders && requested && !orders.some((order) => order.codigo === requested) && <p>El pedido del enlace no figura entre tus entregas activas. Puede haber finalizado o estar asignado a otra persona.</p>}
      <div className="driver-orders">{orders?.map((order) => {
        const selected = gps.tracking?.code === order.codigo
        return <article className={`driver-order ${requested === order.codigo ? 'driver-requested' : ''}`} key={order.codigo}>
          <header><h3>{order.codigo}</h3><span className="order-status status-en_camino"><Truck size={14} /> En camino</span></header>
          <strong>{order.cliente}</strong><p className="driver-address">{order.direccion}</p><p>Referencia: {order.referencia}</p><a className="driver-customer-phone" href={`tel:${order.telefono.replace(/[^+0-9]/g, '')}`}><Phone size={15} /> Cliente: {order.telefono}</a><p className="driver-time">Salida: {date(order.despachado_en)} (Perú)</p>
          <ul>{order.items.map((item, index) => <li key={index}>{item.cantidad} × {item.nombre}</li>)}</ul><p>Total: <strong>S/ {Number(order.total).toFixed(2)}</strong> · Pago: {order.metodo_pago}</p>
          <p className="driver-gps-state">{selected ? gps.tracking.phase === 'permission' ? 'Solicitando permiso de ubicación…' : gps.tracking.phase === 'sharing' ? 'GPS activo en esta página' : 'Esperando señal de ubicación…' : order.seguimiento_gps.estado === 'compartiendo' ? 'GPS compartido desde otra pestaña o dispositivo' : 'GPS sin compartir desde esta página'}</p>
          <div className="driver-order-actions">{selected ? <button className="driver-stop" onClick={() => gps.stop('Dejaste de compartir tu ubicación.')}>Dejar de compartir</button> : <button className="driver-share" onClick={() => gps.start(order.codigo)} disabled={Boolean(gps.tracking)}><MapPin size={16} /> Compartir mi ubicación</button>}<button className="driver-deliver" disabled={Boolean(updating)} onClick={() => deliver(order)}>{updating === order.codigo ? 'Registrando…' : 'Marcar como entregado'}</button></div>
        </article>
      })}</div>
      <section className="driver-history"><h2>Entregas de las últimas 24 horas</h2>{!history.length && <p>Todavía no hay entregas finalizadas.</p>}{history.map((order) => <p key={order.codigo}><strong>{order.codigo}</strong> · Entregado: {date(order.entregado_en)}</p>)}</section>
    </main>
  </div>
}
