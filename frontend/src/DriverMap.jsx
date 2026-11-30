import { useEffect, useRef, useState } from 'react'
import 'leaflet/dist/leaflet.css'
import './driver-panel.css'

export default function DriverMap({ location }) {
  const node = useRef(null)
  const instance = useRef(null)
  const latest = useRef(location)
  const [error, setError] = useState('')
  latest.current = location
  useEffect(() => {
    let active = true
    import('leaflet').then((module) => {
      if (!active || !node.current) return
      const L = module.default || module
      const point = latest.current
      const map = L.map(node.current, { scrollWheelZoom: false }).setView([point.latitud, point.longitud], 16)
      const tiles = L.tileLayer(import.meta.env.VITE_DELIVERY_TILE_URL || 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19, referrerPolicy: 'origin', attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
      }).addTo(map)
      let tileErrors = 0
      tiles.on('tileerror', () => { if (active && ++tileErrors >= 3) setError('No se pudieron cargar algunas partes del mapa. Puedes abrir la ubicación con el enlace inferior.') })
      const marker = L.marker([point.latitud, point.longitud], { icon: L.divIcon({ className: 'delivery-map-pin', html: '<span aria-hidden="true">●</span>', iconSize: [26, 26], iconAnchor: [13, 13] }), title: 'Última posición del repartidor', alt: 'Repartidor' }).addTo(map)
      const circle = L.circle([point.latitud, point.longitud], { radius: point.precision_m, color: '#315c3f', fillOpacity: 0.08, weight: 1 }).addTo(map)
      instance.current = { map, marker, circle }
      map.invalidateSize()
    }).catch(() => { if (active) setError('No se pudo cargar el mapa. Usa el enlace para abrir la ubicación.') })
    return () => { active = false; instance.current?.map.remove(); instance.current = null }
  }, [])
  useEffect(() => {
    const current = instance.current
    if (!current) return
    const position = [location.latitud, location.longitud]
    current.marker.setLatLng(position); current.circle.setLatLng(position).setRadius(location.precision_m)
    current.map.panTo(position, { animate: false })
  }, [location.latitud, location.longitud, location.precision_m])
  return <div className="delivery-map-wrap"><div className="delivery-map" ref={node} role="region" aria-label="Mapa con la última ubicación del repartidor" />{error && <p role="status">{error}</p>}<a href={`https://www.openstreetmap.org/?mlat=${location.latitud}&mlon=${location.longitud}#map=16/${location.latitud}/${location.longitud}`} target="_blank" rel="noopener noreferrer">Abrir ubicación en OpenStreetMap</a></div>
}
