import { useState } from 'react'
import { api, setCode } from '../api'

export default function Login({ onLogin }: { onLogin: (name: string) => void }) {
  const [value, setValue] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true); setError('')
    setCode(value.trim())
    try { onLogin((await api.me()).name) }
    catch { setError('This code is not on the invite list. Check it with your team.') }
    finally { setBusy(false) }
  }

  return (
    <div className="login">
      <div className="login-glow" aria-hidden />
      <div className="login-copy">
        <h1>RoomVision</h1>
        <p className="lead">Real furniture from Armenian stores, placed in your own room at its true size.</p>
      </div>
      <form onSubmit={submit}>
        <label htmlFor="code" className="field-label">Invitation code</label>
        <input id="code" autoFocus type="password" value={value} onChange={e => setValue(e.target.value)}
               autoCapitalize="off" autoCorrect="off" autoComplete="current-password" />
        <button className="primary" disabled={busy || value.trim().length < 6}>{busy ? 'Checking' : 'Enter'}</button>
        {error && <p className="error">{error}</p>}
      </form>
    </div>
  )
}
