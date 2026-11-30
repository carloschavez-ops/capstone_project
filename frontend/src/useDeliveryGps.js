import { useCallback, useEffect, useRef, useState } from 'react'
import { apiFetch, apiJson } from './api.js'

const locate = () => new Promise((resolve, reject) => navigator.geolocation.getCurrentPosition(resolve, reject, {
  enableHighAccuracy: true, maximumAge: 0, timeout: 15000,
}))

export default function useDeliveryGps() {
  const [tracking, setTracking] = useState(null)
  const [message, setMessage] = useState('')
  const session = useRef(null)
  const generation = useRef(0)
  const mounted = useRef(true)

  const stop = useCallback(async (notice = '') => {
    generation.current += 1
    const previous = session.current
    session.current = null
    window.clearTimeout(previous?.timer)
    if (mounted.current) { setTracking(null); if (notice) setMessage(notice) }
    if (previous?.token) {
      try {
        await apiJson(`/api/repartidor/orders/${encodeURIComponent(previous.code)}/gps/stop`, {
          method: 'POST', body: { sesion: previous.token }, keepalive: true,
        })
      } catch (failure) {
        if (mounted.current) setMessage(`Se detuvo el GPS en esta página. No se pudo confirmar el cierre en el servidor: ${failure.message}`)
      }
    }
  }, [])

  useEffect(() => {
    mounted.current = true
    const pause = () => { if (document.hidden && session.current) void stop('GPS pausado al ocultar la página. Pulsa Compartir mi ubicación para reanudar.') }
    const leave = () => { if (session.current) void stop() }
    document.addEventListener('visibilitychange', pause)
    window.addEventListener('pagehide', leave)
    return () => { mounted.current = false; document.removeEventListener('visibilitychange', pause); window.removeEventListener('pagehide', leave); void stop() }
  }, [stop])

  const start = useCallback(async (code) => {
    if (!window.isSecureContext || !navigator.geolocation) {
      setMessage('El GPS requiere HTTPS y un navegador con acceso a ubicación. Puedes gestionar la entrega sin GPS.')
      return
    }
    await stop()
    const attempt = ++generation.current
    const valid = () => mounted.current && generation.current === attempt && !document.hidden
    session.current = { code }
    setTracking({ code, phase: 'permission' })
    setMessage('Autoriza la ubicación cuando el navegador la solicite. Solo se compartirá durante esta entrega.')
    let first
    try {
      first = await locate()
      if (!valid()) return
      const result = await apiJson(`/api/repartidor/orders/${encodeURIComponent(code)}/gps/start`, { method: 'POST', body: { consentimiento: true } })
      if (!valid()) {
        await apiJson(`/api/repartidor/orders/${encodeURIComponent(code)}/gps/stop`, { method: 'POST', body: { sesion: result.sesion }, keepalive: true }).catch(() => {})
        return
      }
      const current = { code, token: result.sesion, sequence: 0, timer: null }
      session.current = current
      async function sample(initial) {
        if (!valid()) return
        try {
          const position = initial || await locate()
          if (!valid()) return
          if (Date.now() - position.timestamp > 20000) throw new Error('El dispositivo devolvió una ubicación antigua. Se intentará de nuevo.')
          const response = await apiFetch(`/api/repartidor/orders/${encodeURIComponent(code)}/gps/location`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ sesion: current.token, secuencia: ++current.sequence,
              latitud: position.coords.latitude, longitud: position.coords.longitude, precision_m: position.coords.accuracy }),
          })
          const result = await response.json()
          if (!valid()) return
          if (!response.ok) {
            if ([400, 401, 403, 404, 409].includes(response.status)) { await stop(result.error || 'El seguimiento ya no está disponible.'); return }
            throw new Error(result.error || 'No se pudo enviar la ubicación. Se intentará de nuevo.')
          }
          setTracking({ code, phase: 'sharing' })
          setMessage('Ubicación compartida con el cliente de esta entrega. Se toma una posición aproximadamente cada 10 segundos.')
        } catch (failure) {
          if (!valid()) return
          if (failure.code === 1) { await stop('Permiso de ubicación rechazado o revocado. Puedes continuar la entrega sin GPS.'); return }
          setTracking({ code, phase: 'signal' })
          setMessage(failure.code === 2 ? 'No se pudo obtener la ubicación. Revisa la señal y el GPS del celular.' : failure.code === 3 ? 'El GPS tardó demasiado. Se intentará nuevamente.' : failure.message)
        }
        if (valid()) current.timer = window.setTimeout(() => sample(), 10000)
      }
      void sample(first)
    } catch (failure) {
      if (!valid()) return
      session.current = null
      setTracking(null)
      setMessage(failure.code === 1 ? 'Permiso de ubicación rechazado. Puedes continuar sin GPS; para activarlo revisa los permisos del navegador.' : failure.code === 2 ? 'No se pudo obtener tu ubicación. Revisa el GPS y la señal.' : failure.code === 3 ? 'No se obtuvo una ubicación a tiempo. Intenta de nuevo.' : failure.message)
    }
  }, [stop])

  return { tracking, message, start, stop }
}
