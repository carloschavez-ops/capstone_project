import { useEffect, useState } from 'react'
import { LogOut, RefreshCw } from 'lucide-react'
import { apiJson } from './api.js'
import brandLogo from './assets/logo-pala.png'
import { ProfileButton } from './ProfilePanel.jsx'
import './waiter.css'

const limaTime = new Intl.DateTimeFormat('es-PE', {
  hour: 'numeric', minute: '2-digit', timeZone: 'America/Lima',
})
const limaDateTime = new Intl.DateTimeFormat('es-PE', {
  dateStyle: 'short', timeStyle: 'short', timeZone: 'America/Lima',
})
const orderStatuses = { listo: 'Listo', entregado: 'Entregado', pagado: 'Pagado' }

function WaiterTickets({ orders, onDeliver, updatingCode }) {
  return (
    <div className="waiter-tickets">
      {orders.map((order) => {
        const state = order.estado || 'listo'
        const date = state === 'listo' ? order.listo_en : order.cerrado_en
        return (
          <article className="admin-order waiter-ticket" key={order.codigo}>
            <header>
              <h3>Mesa {order.numero_mesa}</h3>
              <span className={`order-status status-${state}`}>{orderStatuses[state]}</span>
            </header>
            <p className="waiter-ticket-meta">
              <strong>{order.codigo}</strong>
              {date && <time dateTime={date}>{state === 'listo' ? `Listo a las ${limaTime.format(new Date(date))}` : limaDateTime.format(new Date(date))}</time>}
            </p>
            {order.mesero_nombre && <p className="waiter-ticket-meta">Tomado por {order.mesero_nombre}</p>}
            <ul className="admin-order-items">
              {order.items.map((item, index) => (
                <li key={index}>
                  <span>{item.nombre}{item.tamano && <small>{item.tamano}</small>}</span>
                  <strong>×{item.cantidad}</strong>
                </li>
              ))}
            </ul>
            {onDeliver && state === 'listo' && (
              <button
                className="order-action waiter-deliver"
                type="button"
                disabled={Boolean(updatingCode)}
                onClick={() => onDeliver(order.codigo)}
              >
                {updatingCode === order.codigo ? 'Registrando…' : 'Marcar como entregado'}
              </button>
            )}
          </article>
        )
      })}
    </div>
  )
}

export default function WaiterPanel({ user, onProfile, onLogout, onMenu }) {
  const [tickets, setTickets] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [refresh, setRefresh] = useState(0)
  const [updatingCode, setUpdatingCode] = useState('')
  const [actionError, setActionError] = useState('')
  const [notice, setNotice] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    let timer
    async function loadOrders() {
      setLoading(true)
      try {
        const result = await apiJson('/api/mesero/pedidos?incluir_historial=1', { signal: controller.signal })
        if (controller.signal.aborted) return
        setTickets(result)
        setError('')
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure.message)
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false)
          timer = window.setTimeout(loadOrders, 10000)
        }
      }
    }
    loadOrders()
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [refresh])

  async function deliverOrder(code) {
    setUpdatingCode(code)
    setActionError('')
    setNotice('')
    try {
      await apiJson(`/api/mesero/pedidos/${encodeURIComponent(code)}/entregar`, { method: 'POST' })
      setNotice(`Pedido ${code} entregado.`)
    } catch (failure) {
      setActionError(failure.message)
    } finally {
      setRefresh((value) => value + 1)
      setUpdatingCode('')
    }
  }

  return (
    <>
      <a className="skip-link" href="#pedidos-mesero">Saltar a pedidos</a>
      <header className="site-header waiter-header">
        <a className="brand" href="#pedidos-mesero" aria-label="Pizza Pronto Italiana, pedidos">
          <img className="brand-logo" src={brandLogo} alt="" />
          <span className="brand-name">Pizza Pronto <span className="brand-italiana">Italiana</span></span>
        </a>
        {onMenu && <button className="order-action" onClick={onMenu}>Ver carta y tomar pedido</button>}
        {user && onProfile && <ProfileButton user={user} onClick={onProfile} />}
        <button className="logout-button" onClick={onLogout} aria-label="Cerrar sesión"><LogOut size={17} /><span>Salir</span></button>
      </header>
      <main className="admin-page" id="pedidos-mesero" tabIndex={-1}>
        <div className="admin-page-heading">
          <h1>Panel de mesero<span>.</span></h1>
          <p>Consulta las comandas de mesa que cocina marcó como listas.</p>
        </div>
        <section aria-labelledby="waiter-orders-heading">
          <header className="admin-orders-heading waiter-orders-heading">
            <h2 id="waiter-orders-heading">Pedidos listos</h2>
            <button className="orders-refresh" onClick={() => setRefresh((value) => value + 1)} disabled={loading} aria-label="Actualizar pedidos" title="Actualizar pedidos"><RefreshCw size={16} /></button>
          </header>
          {actionError && <p className="admin-error" role="alert">{actionError}</p>}
          {notice && <p className="admin-saved" role="status">{notice}</p>}
          {error ? <p className="admin-error" role="alert">No se pudieron actualizar las comandas. {error}</p>
            : tickets === null ? <p className="admin-loading" role="status">Cargando comandas…</p>
            : tickets.pedidos.length === 0 ? <p className="waiter-empty" role="status">No hay pedidos de mesa listos por el momento.</p>
            : <WaiterTickets orders={tickets.pedidos} onDeliver={deliverOrder} updatingCode={updatingCode} />}
        </section>
        {!error && tickets?.historial && <section className="waiter-history" aria-labelledby="waiter-history-heading">
          <header className="admin-orders-heading">
            <h2 id="waiter-history-heading">Historial reciente de mesas</h2>
          </header>
          {tickets.historial.length === 0
            ? <p className="waiter-empty">Todavía no hay pedidos entregados o pagados.</p>
            : <WaiterTickets orders={tickets.historial} />}
        </section>}
      </main>
    </>
  )
}
