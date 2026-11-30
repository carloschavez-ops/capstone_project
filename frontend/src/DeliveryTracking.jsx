import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { Phone, RefreshCw, Truck, X } from 'lucide-react'
import { apiJson } from './api.js'
import './delivery-tracking.css'
import DriverMap from './DriverMap.jsx'

const formatTime = (value) => value ? new Intl.DateTimeFormat('es-PE', {
  dateStyle: 'short', timeStyle: 'short', timeZone: 'America/Lima',
}).format(new Date(value)) : ''
const steps = [
  ['recibido', 'Recibido', 'creado_en'],
  ['en_preparacion', 'En preparación', 'preparacion_inicio_en'],
  ['listo', 'Listo para salir', 'listo_en'],
  ['en_camino', 'En camino', 'despachado_en'],
  ['entregado', 'Entregado', 'entregado_en'],
]
const statusText = Object.fromEntries(steps.map(([key, label]) => [key, label]))
const terminal = (state) => ['pagado', 'entregado', 'anulado'].includes(state)

export function DeliveryProgress({ initialOrder, live = false }) {
  const [order, setOrder] = useState(initialOrder)
  const [error, setError] = useState('')
  useEffect(() => { setOrder(initialOrder) }, [initialOrder])
  useEffect(() => {
    if (!live || terminal(initialOrder.estado)) return
    let active = true
    let timer
    const controller = new AbortController()
    async function update() {
      try {
        const result = await apiJson(`/api/orders/${encodeURIComponent(initialOrder.codigo)}`, { signal: controller.signal, cache: 'no-store' })
        if (!active) return
        setOrder(result.pedido)
        setError('')
        if (terminal(result.pedido.estado)) return
      } catch (failure) {
        if (!active) return
        setError(failure.message)
      }
      if (active) timer = window.setTimeout(update, 10000)
    }
    update()
    return () => { active = false; controller.abort(); window.clearTimeout(timer) }
  }, [initialOrder.codigo, initialOrder.estado, live])

  const position = order.estado === 'pagado' ? 4 : steps.findIndex(([key]) => key === order.estado)
  return <section className="delivery-progress" aria-label={`Seguimiento de ${order.codigo}`}>
    <div className="delivery-progress-heading"><Truck size={20} /><strong>{order.estado === 'anulado' ? 'Pedido anulado' : statusText[order.estado] || (order.estado === 'pagado' ? 'Entregado · pago registrado' : order.estado)}</strong></div>
    {order.estado === 'anulado' ? <p role="status">Este pedido fue anulado. {order.motivo_anulacion}</p> : <ol className="delivery-steps">{steps.map(([key, label, date], index) => <li key={key} className={index <= position ? 'complete' : ''} aria-current={index === position ? 'step' : undefined}><span className="delivery-step-dot">{index + 1}</span><span><strong>{label}</strong>{order[date] && <time dateTime={order[date]}>{formatTime(order[date])}</time>}</span></li>)}</ol>}
    {order.despachado_en && order.repartidor_nombre && <div className="delivery-driver"><small>TU REPARTIDOR</small><strong>{order.repartidor_nombre}</strong><span>Salida: {formatTime(order.despachado_en)} (hora de Perú)</span><a href={`tel:${order.repartidor_telefono.replace(/[^+0-9]/g, '')}`}><Phone size={16} /> Llamar: {order.repartidor_telefono}</a></div>}
    {!order.despachado_en && !terminal(order.estado) && <p>Al salir a reparto verás aquí el nombre, teléfono y hora de salida del repartidor.</p>}
    {order.estado === 'en_camino' && <DeliveryLocation location={order.seguimiento_gps} />}
    <p className="delivery-update-note">Estados actualizados por el local. Horarios de Perú. {live && !terminal(order.estado) ? 'Se consulta automáticamente cada 10 segundos.' : ''}</p>
    {error && <p className="delivery-error" role="alert">No se pudo actualizar: {error} Se muestra el último estado recibido.</p>}
  </section>
}

function DeliveryLocation({ location }) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), 5000); return () => window.clearInterval(timer) }, [])
  const fresh = location?.estado === 'compartiendo' && location.latitud != null && now - new Date(location.actualizado_en).getTime() <= 60000
  return <div className="delivery-location"><h4>Ubicación del repartidor</h4>
    {fresh ? <><DriverMap location={location} /><p>Última ubicación: {formatTime(location.actualizado_en)}. Precisión indicada por el dispositivo: ±{Math.round(location.precision_m)} m.</p></>
      : <p>{location?.estado === 'sin_senal' || location?.estado === 'compartiendo' ? 'Ubicación sin actualizar. El repartidor puede haber perdido señal o cerrado la página.' : 'El repartidor todavía no está compartiendo su ubicación o la ha detenido.'} Puedes comunicarte mediante su teléfono.</p>}
  </div>
}

export default function DeliveryTracking({ user }) {
  const [open, setOpen] = useState(false)
  const [orders, setOrders] = useState([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [updated, setUpdated] = useState(null)
  const [refresh, setRefresh] = useState(0)
  useEffect(() => {
    if (!open) return
    let active = true
    let timer
    const controller = new AbortController()
    setLoading(true)
    async function load() {
      try {
        const result = await apiJson('/api/orders', { signal: controller.signal, cache: 'no-store' })
        if (!active) return
        setOrders(result.pedidos)
        setUpdated(new Date().toISOString())
        setError('')
      } catch (failure) {
        if (!active) return
        setError(failure.message)
      } finally {
        if (active) { setLoading(false); timer = window.setTimeout(load, 10000) }
      }
    }
    load()
    return () => { active = false; controller.abort(); window.clearTimeout(timer) }
  }, [open, refresh])
  return <>
    <button className="delivery-tracking-trigger" onClick={() => setOpen(true)} aria-label="Mi delivery"><Truck size={18} /><span>Mi delivery</span></button>
    {open && createPortal(<div className="overlay delivery-tracking-overlay" onMouseDown={(event) => { if (event.target === event.currentTarget) setOpen(false) }}>
      <section className="delivery-tracking-dialog" role="dialog" aria-modal="true" aria-labelledby="delivery-tracking-title">
        <header><div><p className="eyebrow">PIZZA PRONTO ITALIANA</p><h2 id="delivery-tracking-title">Mi delivery</h2></div><button className="icon-button" onClick={() => setOpen(false)} aria-label="Cerrar seguimiento"><X size={22} /></button></header>
        <p>Tus últimos 30 pedidos por delivery. El avance se actualiza cada 10 segundos.</p>
        {!user.id && <p className="delivery-update-note">Como invitado, podrás consultar los pedidos de esta sesión mientras siga activa. Con una cuenta puedes volver a consultarlos al iniciar sesión.</p>}
        <button className="delivery-refresh" onClick={() => setRefresh((value) => value + 1)} disabled={loading}><RefreshCw size={16} /> Actualizar</button>
        {updated && <p className="delivery-update-note">Última consulta: {formatTime(updated)}</p>}
        {error && <p className="delivery-error" role="alert">{error} {orders.length > 0 && 'Se muestran los últimos datos recibidos.'}</p>}
        {loading && <p role="status">Consultando tus pedidos…</p>}
        {!loading && !error && !orders.length && <p>Todavía no tienes pedidos por delivery.</p>}
        {orders.map((order) => <article className="delivery-tracking-card" key={order.codigo}><h3>{order.codigo}</h3><p>{order.items.map((item) => `${item.cantidad} × ${item.nombre}`).join(' · ')}</p><p>Entrega: {order.direccion}</p><DeliveryProgress initialOrder={order} /></article>)}
      </section>
    </div>, document.getElementById('root'))}
  </>
}
