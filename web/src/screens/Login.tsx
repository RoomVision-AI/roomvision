import { useState } from 'react'
import { api, setCode } from '../api'
import { IconRoller, IconSofa, IconSparkle } from '../components/icons'

export default function Login({ onLogin }: { onLogin: (name: string) => void }) {
  const [value, setValue] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true); setError('')
    setCode(value.trim())
    try { onLogin((await api.me()).name) }
    catch { setError('This code is not on the invite list.') }
    finally { setBusy(false) }
  }

  return (
    <div className="login">
      <div className="login-hero">
        <div className="login-tiles" aria-hidden><div><IconSofa /></div><div><IconSparkle /></div><div><IconRoller /></div></div>
        <h1><span>Furnish</span> your room with real furniture</h1>
        <p>From Armenian stores, placed in your own photo at its true size.</p>
      </div>
      <form onSubmit={submit}>
        <input id="code" aria-label="Invitation code" placeholder="Invitation code" type="password" value={value} onChange={e => setValue(e.target.value)}
               autoCapitalize="off" autoCorrect="off" autoComplete="current-password" />
        <button className="primary continue" disabled={busy || value.trim().length < 6}>{busy ? 'Checking…' : 'Continue'}</button>
        {error && <p className="error">{error}</p>}
      </form>
    </div>
  )
}
