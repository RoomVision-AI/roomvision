import { useEffect, useState } from 'react'
import { api, clearCode, savedCode, setCode, type Options } from './api'
import Login from './screens/Login'
import Projects from './screens/Projects'
import ProjectScreen from './screens/ProjectScreen'
import Setup from './screens/Setup'

type View = { name: 'rooms' } | { name: 'setup' } | { name: 'room'; id: string }

export default function App() {
  const [user, setUser] = useState<string | null>(null)
  const [checking, setChecking] = useState(true)
  const [view, setView] = useState<View>({ name: 'rooms' })
  const [options, setOptions] = useState<Options | undefined>()

  useEffect(() => {
    const c = savedCode()
    if (!c) { setChecking(false); return }
    setCode(c)
    api.me().then(me => setUser(me.name)).catch(() => clearCode()).finally(() => setChecking(false))
  }, [])
  useEffect(() => { if (user) api.options().then(setOptions).catch(() => {}) }, [user])

  if (checking) return <div className="center mist">RoomVision</div>
  if (!user) return <Login onLogin={setUser} />
  if (view.name === 'setup') return <Setup options={options} onCancel={() => setView({ name: 'rooms' })} onCreated={id => setView({ name: 'room', id })} />

  return (
    <div className="app">
      <header className="topbar">
        {view.name === 'room'
          ? <button className="icon-btn" onClick={() => setView({ name: 'rooms' })} aria-label="All rooms"><span className="back">‹</span> Rooms</button>
          : <span className="wordmark">RoomVision</span>}
        <button className="ghost small" onClick={() => { clearCode(); setUser(null); setView({ name: 'rooms' }) }}>Log out {user}</button>
      </header>
      {view.name === 'room'
        ? <ProjectScreen projectId={view.id} options={options} />
        : <Projects options={options} onOpen={id => setView({ name: 'room', id })} onNew={() => setView({ name: 'setup' })} />}
    </div>
  )
}
