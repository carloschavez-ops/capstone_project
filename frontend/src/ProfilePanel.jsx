import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Save, UserRound } from 'lucide-react'
import { apiJson } from './api.js'
import brandLogo from './assets/logo-pala.png'
import './profile.css'

function ProfileAvatar({ source, large = false }) {
  const [failedSource, setFailedSource] = useState('')
  return (
    <span className={large ? 'profile-avatar profile-avatar-large' : 'profile-avatar'}>
      {source && failedSource !== source
        ? <img src={source} alt="Foto de perfil" onError={() => setFailedSource(source)} />
        : <UserRound aria-hidden="true" />}
    </span>
  )
}

export function ProfileButton({ user, onClick }) {
  return (
    <button className="profile-trigger" onClick={onClick} aria-label="Mi perfil" title="Mi perfil">
      <ProfileAvatar source={user.foto_perfil} />
      <span>Mi perfil</span>
    </button>
  )
}

export default function ProfilePanel({ user, onSaved, onExit }) {
  const [name, setName] = useState(user.nombre)
  const [email, setEmail] = useState(user.email)
  const [photo, setPhoto] = useState(null)
  const [removePhoto, setRemovePhoto] = useState(false)
  const [preview, setPreview] = useState('')
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const photoInput = useRef(null)
  const minimum = user.rol === 'cliente' ? 8 : 12
  const credentialsChanged = email.trim().toLowerCase() !== user.email.toLowerCase() || Boolean(newPassword)
  const changed = name.trim() !== user.nombre || email.trim().toLowerCase() !== user.email.toLowerCase()
    || Boolean(photo) || (removePhoto && Boolean(user.foto_perfil)) || Boolean(newPassword)

  useEffect(() => {
    if (!photo) {
      setPreview('')
      return
    }
    const source = URL.createObjectURL(photo)
    setPreview(source)
    return () => URL.revokeObjectURL(source)
  }, [photo])

  function selectPhoto(event) {
    const file = event.target.files?.[0]
    setError('')
    setNotice('')
    if (!file) return
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 2 * 1024 * 1024) {
      setError('Selecciona una foto JPG, PNG o WEBP de hasta 2 MB.')
      event.target.value = ''
      return
    }
    setPhoto(file)
    setRemovePhoto(false)
  }

  async function save(event) {
    event.preventDefault()
    setError('')
    setNotice('')
    if (newPassword && newPassword !== confirmation) {
      setError('Las contraseñas nuevas no coinciden.')
      return
    }
    if (!window.confirm('¿Seguro que deseas guardar los cambios de tu perfil?')) return
    const data = new FormData()
    data.set('nombre', name.trim())
    data.set('email', email.trim().toLowerCase())
    data.set('confirmar_cambios', 'true')
    data.set('quitar_foto', String(removePhoto))
    if (photo) data.set('foto', photo)
    if (credentialsChanged) data.set('password_actual', currentPassword)
    if (newPassword) {
      data.set('password_nueva', newPassword)
      data.set('password_confirmacion', confirmation)
    }
    setBusy(true)
    try {
      const result = await apiJson('/api/profile', { method: 'PATCH', body: data })
      setName(result.user.nombre)
      setEmail(result.user.email)
      setPhoto(null)
      if (photoInput.current) photoInput.current.value = ''
      setRemovePhoto(false)
      setCurrentPassword('')
      setNewPassword('')
      setConfirmation('')
      onSaved(result.user)
      setNotice(result.mensaje)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="profile-page">
      <header className="profile-header">
        <img src={brandLogo} alt="Pizza Pronto Italiana" />
        <button className="profile-back" onClick={onExit} disabled={busy} aria-label="Salir del perfil y volver a la carta">
          <ArrowLeft size={17} /> Salir a la carta
        </button>
      </header>
      <main className="profile-content">
        <h1>Mi perfil</h1>
        <form className="profile-form" onSubmit={save}>
          <fieldset disabled={busy} className="profile-photo-fields">
            <legend>Foto de perfil</legend>
            <ProfileAvatar source={preview || (removePhoto ? '' : user.foto_perfil)} large />
            <label className="profile-photo-input">Cambiar foto
              <input ref={photoInput} type="file" accept="image/jpeg,image/png,image/webp" onChange={selectPhoto} />
            </label>
            <small>JPG, PNG o WEBP. Máximo 2 MB.</small>
            {(photo || (!removePhoto && user.foto_perfil)) && <button type="button" className="profile-remove-photo" onClick={() => {
              setPhoto(null)
              if (photoInput.current) photoInput.current.value = ''
              setRemovePhoto(true)
              setNotice('')
            }}>Quitar foto</button>}
          </fieldset>
          <fieldset disabled={busy} className="profile-account-fields">
            <legend>Datos de la cuenta</legend>
            <label>Nombre<input required maxLength={120} autoComplete="name" value={name} onChange={(event) => { setName(event.target.value); setNotice('') }} /></label>
            <label>Correo electrónico<input required type="email" maxLength={254} autoComplete="email" value={email} onChange={(event) => { setEmail(event.target.value); setNotice('') }} /></label>
          </fieldset>
          <fieldset disabled={busy} className="profile-password-fields">
            <legend>Cambiar contraseña</legend>
            <label>Nueva contraseña<input type="password" minLength={minimum} maxLength={256} autoComplete="new-password" value={newPassword} onChange={(event) => { setNewPassword(event.target.value); setNotice('') }} /></label>
            <small>Completa estos campos para cambiar tu contraseña. Mínimo {minimum} caracteres.</small>
            <label>Confirmar nueva contraseña<input type="password" required={Boolean(newPassword)} maxLength={256} autoComplete="new-password" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} /></label>
            {credentialsChanged && <label>Contraseña actual<input type="password" required maxLength={256} autoComplete="current-password" value={currentPassword} onChange={(event) => setCurrentPassword(event.target.value)} /></label>}
          </fieldset>
          {error && <p className="profile-error" role="alert">{error}</p>}
          {notice && <p className="profile-notice" role="status">{notice}</p>}
          <div className="profile-actions">
            <button type="submit" className="profile-save" disabled={busy || !changed}><Save size={17} />{busy ? 'Guardando…' : 'Guardar cambios'}</button>
            <button type="button" className="profile-back" onClick={onExit} disabled={busy}>Salir a la carta</button>
          </div>
        </form>
      </main>
    </div>
  )
}
