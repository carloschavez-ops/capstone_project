import { useEffect, useState } from 'react'
import { ArrowLeft, Check, Clock3, Plus, RefreshCw, Save } from 'lucide-react'
import './admin-orders.css'
import PizzaCreateForm from './PizzaCreateForm.jsx'
import AdminDashboard from './AdminDashboard.jsx'
import OperationsPanel from './OperationsPanel.jsx'
import { apiFetch as fetch, apiJson } from './api.js'

const UNITS = ['unidad', 'g', 'kg', 'ml', 'l', 'paquete']
const ORDER_STATES = {
  recibido: 'Recibido',
  en_preparacion: 'En preparación',
  listo: 'Listo',
  en_camino: 'En camino',
  entregado: 'Entregado',
  pagado: 'Pagado',
  anulado: 'Anulado',
}
const ORDER_ACTIONS = {
  recibido: { estado: 'en_preparacion', label: 'Iniciar preparación' },
  en_preparacion: { estado: 'listo', label: 'Marcar lista' },
  listo: { estado: 'entregado', label: 'Confirmar entrega' },
  en_camino: { estado: 'entregado', label: 'Confirmar entrega' },
  entregado: { estado: 'pagado', label: 'Registrar pago' },
}

function orderAction(order) {
  return order.tipo_entrega === 'delivery' && order.estado === 'listo'
    ? { estado: 'en_camino', label: 'Confirmar salida a reparto' }
    : ORDER_ACTIONS[order.estado]
}

function formatOrderDate(value) {
  return new Intl.DateTimeFormat('es-PE', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
}

export default function AdminPanel({ user, onBack, onPizzaCreated }) {
  const isAdmin = user?.rol === 'admin'
  const canCancel = isAdmin || user?.rol === 'caja'
  const canViewStock = isAdmin || user?.rol === 'cocina'
  const [inventory, setInventory] = useState({ categorias: [], ingredientes: [] })
  const [orders, setOrders] = useState([])
  const [activeTab, setActiveTab] = useState('pedidos')
  const [loading, setLoading] = useState(true)
  const [ordersLoading, setOrdersLoading] = useState(true)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')
  const [newItem, setNewItem] = useState({ nombre: '', cantidad: '', unidad: 'kg', categoria: 'Otros' })
  const [adding, setAdding] = useState(false)
  const [pizzaFormOpen, setPizzaFormOpen] = useState(false)
  const [updatingCode, setUpdatingCode] = useState('')
  const [times, setTimes] = useState({ inicio_segundos: 10, minutos_por_pizza: 8 })
  const [draftTimes, setDraftTimes] = useState(null)
  const [cancelReasons, setCancelReasons] = useState({})
  const [couriers, setCouriers] = useState({})
  const [drivers, setDrivers] = useState([])
  const [driverError, setDriverError] = useState('')
  const hasReceivedOrders = orders.some((order) => order.estado === 'recibido')

  useEffect(() => {
    if (!canCancel) return
    let active = true
    apiJson('/api/delivery/drivers').then((result) => { if (active) setDrivers(result.repartidores) })
      .catch((failure) => { if (active) setDriverError(failure.message) })
    return () => { active = false }
  }, [canCancel])

  async function loadOrders() {
    setError('')
    try {
      const response = await fetch('/api/admin/orders')
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'No se pudieron cargar los pedidos.')
      setOrders(result.pedidos)
      if (result.tiempos) setTimes(result.tiempos)
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setOrdersLoading(false)
    }
  }

  async function loadInventory() {
    setError('')
    try {
      const response = await fetch('/api/admin/inventory')
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'No se pudo cargar el inventario.')
      setInventory(result)
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadOrders()
    const interval = window.setInterval(loadOrders, hasReceivedOrders ? 1000 : 5000)
    return () => window.clearInterval(interval)
  }, [hasReceivedOrders])

  useEffect(() => {
    if (activeTab === 'inventario') loadInventory()
  }, [activeTab])

  async function advanceOrder(order) {
    const action = orderAction(order)
    if (action?.estado === 'en_camino') {
      const courier = couriers[order.codigo] || {}
      if (!courier.repartidor_nombre?.trim() || !courier.repartidor_telefono?.trim()) {
        setError('Completa el nombre y teléfono del repartidor antes de despachar.')
        return
      }
      if (!window.confirm(`¿Confirmas la salida del pedido ${order.codigo} con ${courier.repartidor_nombre}? El cliente verá sus datos y la hora de salida.`)) return
    }
    if (!action) return
    setUpdatingCode(order.codigo)
    setError('')
    try {
      const response = await fetch(`/api/admin/orders/${encodeURIComponent(order.codigo)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ estado: action.estado, ...(action.estado === 'en_camino' ? couriers[order.codigo] : {}) }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'No se pudo actualizar el pedido.')
      await loadOrders()
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setUpdatingCode('')
    }
  }

  async function cancelOrder(event, order) {
    event.preventDefault()
    const reason = (cancelReasons[order.codigo] || '').trim()
    if (!reason) {
      setError('Indica el motivo de la anulación.')
      return
    }
    const products = order.items.map((item) => `${item.cantidad} × ${item.nombre}`).join('\n')
    const location = order.numero_mesa ? `Mesa ${order.numero_mesa}` : order.tipo_entrega.replaceAll('_', ' ')
    const stockNotice = order.stock_estado === 'legacy'
      ? 'Este pedido histórico requiere conciliar manualmente el stock.'
      : 'Se devolverán al inventario las cantidades descontadas de este pedido.'
    if (!window.confirm(`¿Confirmas la anulación de ${order.codigo}?\n${location}\n${products}\nTotal S/ ${Number(order.total).toFixed(2)}\nMotivo: ${reason}\n\n${stockNotice}`)) return
    setUpdatingCode(order.codigo)
    setError('')
    try {
      await apiJson(`/api/admin/orders/${encodeURIComponent(order.codigo)}`, {
        method: 'PATCH',
        body: { estado: 'anulado', motivo: reason, confirmar_anulacion: true },
      })
      await loadOrders()
    } catch (failure) {
      setError(failure.message)
    } finally {
      setUpdatingCode('')
    }
  }

  function updateRow(itemId, changes) {
    setInventory((current) => ({
      ...current,
      ingredientes: current.ingredientes.map((item) => item.item_id === itemId ? { ...item, ...changes } : item),
    }))
  }

  async function saveRow(item) {
    setError('')
    setSaved('')
    try {
      const response = await fetch(`/api/admin/inventory/ingrediente/${encodeURIComponent(item.item_id)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ cantidad: item.cantidad, unidad: item.unidad }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'No se pudo guardar la cantidad.')
      updateRow(item.item_id, result.item)
      setSaved(item.item_id)
    } catch (requestError) {
      setError(requestError.message)
    }
  }

  async function addIngredient(event) {
    event.preventDefault()
    setAdding(true)
    setError('')
    try {
      const response = await fetch('/api/admin/inventory', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...newItem, cantidad: Number(newItem.cantidad) }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'No se pudo agregar el insumo.')
      setInventory((current) => ({
        ...current,
        categorias: current.categorias.includes(result.item.categoria) ? current.categorias : [...current.categorias, result.item.categoria],
        ingredientes: [...current.ingredientes, result.item].sort((a, b) => a.nombre.localeCompare(b.nombre, 'es')),
      }))
      setNewItem({ nombre: '', cantidad: '', unidad: 'kg', categoria: result.item.categoria })
      setSaved(result.item.item_id)
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setAdding(false)
    }
  }

  return (
    <section className="admin-page">
      <div className="admin-page-heading">
        <button className="admin-back" onClick={onBack}><ArrowLeft size={16} /> Volver a la carta</button>
        <p className="eyebrow">GESTIÓN DE COCINA</p>
        <h1>{isAdmin ? 'Panel admin' : user?.rol === 'cocina' ? 'Cocina' : 'Caja'}<span>.</span></h1>
        <p>Pedidos, preparación y stock del local.</p>
        {isAdmin && <button className="admin-add-pizza" onClick={() => setPizzaFormOpen(true)}><Plus size={16} /> Agregar pizza</button>}
      </div>

      {error && <p className="admin-error" role="alert">{error}</p>}
      {saved && <p className="admin-saved" role="status"><Check size={15} /> Cambios guardados</p>}
      <div className="admin-tabs" role="group" aria-label="Administración">
        <button aria-pressed={activeTab === 'pedidos'} className={activeTab === 'pedidos' ? 'active' : ''} onClick={() => setActiveTab('pedidos')}>Pedidos <span>{orders.filter((order) => order.estado !== 'pagado').length}</span></button>
        {canViewStock && <button aria-pressed={activeTab === 'inventario'} className={activeTab === 'inventario' ? 'active' : ''} onClick={() => setActiveTab('inventario')}>Inventario</button>}
        {isAdmin && <button aria-pressed={activeTab === 'dashboard'} className={activeTab === 'dashboard' ? 'active' : ''} onClick={() => setActiveTab('dashboard')}>Dashboard</button>}
        {isAdmin && ['Personal', 'Recetas', 'Reportes', 'Auditoría', 'Respaldos', 'Piloto', 'Indicadores'].map((tab) => <button key={tab} aria-pressed={activeTab === tab} className={activeTab === tab ? 'active' : ''} onClick={() => setActiveTab(tab)}>{tab}</button>)}
      </div>

      {['Personal', 'Recetas', 'Reportes', 'Auditoría', 'Respaldos', 'Piloto', 'Indicadores'].includes(activeTab) && isAdmin ? <OperationsPanel section={activeTab} /> : activeTab === 'dashboard' ? <AdminDashboard /> : activeTab === 'pedidos' ? (
        <section className="admin-orders-section" aria-label="Pedidos recibidos">
          <header className="admin-orders-heading">
            <div><p className="eyebrow">COCINA Y CAJA</p><h2>Pedidos</h2></div>
            <button className="orders-refresh" onClick={loadOrders} disabled={ordersLoading} aria-label="Actualizar pedidos" title="Actualizar pedidos"><RefreshCw size={16} /></button>
          </header>
          <p className="orders-estimate-note"><Clock3 size={14} /> Estimado orientativo: {times.minutos_por_pizza} minutos por pizza. Inicio automático después de {times.inicio_segundos} segundos, si hay stock.</p>
          {isAdmin && <details className="ops-panel"><summary>Configurar tiempos de preparación</summary><form className="ops-form" onSubmit={async (e) => {
            e.preventDefault()
            try { await apiJson('/api/admin/order-settings', { method: 'PUT', body: draftTimes || times }); setDraftTimes(null); await loadOrders(); setSaved('tiempos') } catch (failure) { setError(failure.message) }
          }}><label>Espera para iniciar (segundos)<input type="number" min="0" max="3600" value={(draftTimes || times).inicio_segundos} onChange={(e) => setDraftTimes({ ...(draftTimes || times), inicio_segundos: Number(e.target.value) })} /></label><label>Minutos por pizza<input type="number" min="1" max="120" value={(draftTimes || times).minutos_por_pizza} onChange={(e) => setDraftTimes({ ...(draftTimes || times), minutos_por_pizza: Number(e.target.value) })} /></label><button>Guardar tiempos</button></form></details>}
          {ordersLoading ? <p className="admin-loading">Cargando pedidos...</p> : orders.length === 0 ? (
            <p className="orders-empty">Todavía no hay pedidos.</p>
          ) : (
            <div className="admin-order-list">
              {orders.map((order) => {
                const candidate = orderAction(order)
                const action = candidate && (isAdmin || (user?.rol === 'cocina' && ['en_preparacion', 'listo'].includes(candidate.estado)) || (user?.rol === 'caja' && ['en_camino', 'entregado', 'pagado'].includes(candidate.estado))) ? candidate : null
                const itemCount = order.items.reduce((sum, item) => sum + item.cantidad, 0)
                return (
                  <article className="admin-order" key={order.codigo}>
                    <div className="admin-order-top">
                      <div><strong className="admin-order-code">{order.codigo}</strong><time dateTime={order.creado_en}>{formatOrderDate(order.creado_en)}</time></div>
                      <span className={`order-status status-${order.estado}`}>{ORDER_STATES[order.estado] || order.estado}</span>
                    </div>
                    <div className="admin-order-customer">
                      <strong>{order.cliente}</strong><a href={`tel:${order.telefono}`}>{order.telefono}</a>
                      <span>{order.tipo_entrega === 'delivery' ? 'Delivery' : order.tipo_entrega === 'retiro_local' ? 'Retiro en local' : `Mesa ${order.numero_mesa}`}</span>
                    </div>
                    {order.mesero_nombre && <p className="admin-order-address">Pedido tomado por {order.mesero_nombre}</p>}
                    {order.tipo_entrega === 'delivery' && <p className="admin-order-address">{order.direccion}{order.referencia ? ` · ${order.referencia}` : ''}</p>}
                    {order.despachado_en && <div className="delivery-dispatch-summary"><strong>Repartidor: {order.repartidor_nombre}</strong><a href={`tel:${order.repartidor_telefono.replace(/[^+0-9]/g, '')}`}>{order.repartidor_telefono}</a><span>Salió: {formatOrderDate(order.despachado_en)}</span>{order.entregado_en && <span>Entregado: {formatOrderDate(order.entregado_en)}</span>}</div>}
                    {action?.estado === 'en_camino' && <div className="delivery-dispatch-fields"><strong>Datos del repartidor</strong><label>Cuenta del repartidor<select aria-label="Cuenta del repartidor" value={couriers[order.codigo]?.repartidor_id || ''} onChange={(event) => {
                      const driver = drivers.find((entry) => entry.id === Number(event.target.value))
                      setCouriers({ ...couriers, [order.codigo]: { ...couriers[order.codigo], repartidor_id: driver?.id || null, repartidor_nombre: driver?.nombre || '' } })
                    }}><option value="">Sin cuenta asignada (solo estados y teléfono)</option>{drivers.map((driver) => <option key={driver.id} value={driver.id}>{driver.nombre}</option>)}</select></label>{driverError && <small role="alert">No se pudieron consultar los repartidores: {driverError}</small>}{!drivers.length && !driverError && <small>Crea las cuentas con función Repartidor desde Personal para habilitar el GPS.</small>}<label>Nombre del repartidor<input readOnly={Boolean(couriers[order.codigo]?.repartidor_id)} maxLength={120} value={couriers[order.codigo]?.repartidor_nombre || ''} onChange={(event) => setCouriers({ ...couriers, [order.codigo]: { ...couriers[order.codigo], repartidor_nombre: event.target.value } })} /></label><label>Teléfono del repartidor<input type="tel" maxLength={30} value={couriers[order.codigo]?.repartidor_telefono || ''} onChange={(event) => setCouriers({ ...couriers, [order.codigo]: { ...couriers[order.codigo], repartidor_telefono: event.target.value } })} /></label><small>Estos datos se mostrarán al cliente al confirmar la salida.</small></div>}
                    {order.repartidor_id && order.estado === 'en_camino' && <p className="delivery-access-link"><a href={`/?reparto=${encodeURIComponent(order.codigo)}`} target="_blank" rel="noopener noreferrer">Enlace para el repartidor</a><small>Compártelo con la persona asignada. Debe iniciar sesión con su cuenta para acceder.</small></p>}
                    <ul className="admin-order-items">
                      {order.items.map((item, index) => <li key={`${item.nombre}-${index}`}><span>{item.cantidad} × {item.nombre} <small>{item.tamano}</small></span><strong>S/ {Number(item.total).toFixed(2)}</strong></li>)}
                    </ul>
                    {order.problema_preparacion && <p role="alert" className="admin-error">{order.problema_preparacion}</p>}
                    {order.motivo_anulacion && <p>Anulado: {order.motivo_anulacion}</p>}
                    {canCancel && ['recibido', 'en_preparacion', 'listo'].includes(order.estado) && <details className="ops-panel"><summary>Anular pedido</summary><form className="ops-form" onSubmit={(event) => cancelOrder(event, order)}>
                      <label>Motivo de anulación<input required maxLength={500} value={cancelReasons[order.codigo] || ''} onChange={(e) => setCancelReasons({ ...cancelReasons, [order.codigo]: e.target.value })} /></label>
                      <button disabled={Boolean(updatingCode)}>Revisar anulación</button>
                    </form></details>}
                    <div className="admin-order-bottom">
                      <div className="admin-order-total"><span>{itemCount} {itemCount === 1 ? 'artículo' : 'artículos'} · {order.metodo_pago}</span><strong>S/ {Number(order.total).toFixed(2)}</strong></div>
                      {order.estado === 'pagado' ? <span className="order-paid"><Check size={15} /> Pago registrado</span> : <div className="admin-order-controls">
                        {order.estimado_minutos !== null && <span className="order-eta"><Clock3 size={15} /> Salida estimada en ~{order.estimado_minutos} min</span>}
                        {order.estado === 'recibido' && <span className="order-auto-start">Preparación automática en breve</span>}
                        {action && <button className="order-action" onClick={() => advanceOrder(order)} disabled={updatingCode === order.codigo}>{updatingCode === order.codigo ? 'Actualizando...' : action.label}</button>}
                      </div>}
                    </div>
                  </article>
                )
              })}
            </div>
          )}
          <p className="orders-payment-note">“Registrar pago” confirma el cobro realizado en caja; no procesa pagos en línea.</p>
        </section>
      ) : loading ? <p className="admin-loading">Cargando inventario...</p> : (
        <div className="inventory-sections">
          <section className="inventory-section">
            <header><div><p className="eyebrow">STOCK DEL LOCAL</p><h2>Inventario</h2></div><span>{inventory.ingredientes.length} insumos</span></header>
            {isAdmin && <form className="new-inventory-form" onSubmit={addIngredient}>
              <label>Nuevo insumo<input required maxLength={120} placeholder="Nombre del insumo" value={newItem.nombre} onChange={(event) => setNewItem({ ...newItem, nombre: event.target.value })} /></label>
              <label>Categoría<select value={newItem.categoria} onChange={(event) => setNewItem({ ...newItem, categoria: event.target.value })}>{inventory.categorias.map((category) => <option key={category} value={category}>{category}</option>)}{!inventory.categorias.includes('Otros') && <option value="Otros">Otros</option>}</select></label>
              <label>Unidad<select value={newItem.unidad} onChange={(event) => setNewItem({ ...newItem, unidad: event.target.value })}>{UNITS.map((unit) => <option key={unit} value={unit}>{unit}</option>)}</select></label>
              <label>Cantidad inicial<input required type="number" min="0" step="any" value={newItem.cantidad} onChange={(event) => setNewItem({ ...newItem, cantidad: event.target.value })} /></label>
              <button className="primary-button" disabled={adding}><Plus size={16} /> Agregar insumo</button>
            </form>}
          </section>
          {inventory.categorias.map((category) => {
            const items = inventory.ingredientes.filter((item) => item.categoria === category)
            if (!items.length) return null
            return <section className="inventory-section" key={category}>
              <header><div><p className="eyebrow">ALMACÉN</p><h2>{category}</h2></div><span>{items.length} insumos</span></header>
              <div className="inventory-labels"><span>Insumo</span><span>Existencias</span><span>Unidad</span><span></span></div>
              <div className="inventory-rows">
                {items.map((item) => (
                  <div className="inventory-row" key={item.item_id}>
                    <strong>{item.nombre}</strong>
                    <input disabled={!isAdmin} aria-label={`Cantidad de ${item.nombre}`} type="number" min="0" step="any" value={item.cantidad} onChange={(event) => updateRow(item.item_id, { cantidad: event.target.value })} />
                    <select disabled={!isAdmin} aria-label={`Unidad de ${item.nombre}`} value={item.unidad} onChange={(event) => updateRow(item.item_id, { unidad: event.target.value })}>{UNITS.map((unit) => <option key={unit} value={unit}>{unit}</option>)}</select>
                    {isAdmin && <button className="save-stock" onClick={() => saveRow(item)} aria-label={`Guardar ${item.nombre}`} title="Guardar"><Save size={16} /></button>}
                  </div>
                ))}
              </div>
            </section>
          })}
        </div>
      )}
      {pizzaFormOpen && <PizzaCreateForm onClose={() => setPizzaFormOpen(false)} onCreated={async () => {
        await onPizzaCreated()
        setSaved('Pizza agregada al catálogo')
      }} />}
    </section>
  )
}
