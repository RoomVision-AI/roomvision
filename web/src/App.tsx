import { useEffect, useState } from 'react'
import { api, clearCode, savedCode, setCode, type Options, type SimilarProduct } from './api'
import Login from './screens/Login'
import Home, { type QuickAction } from './screens/Home'
import Projects from './screens/Projects'
import ProjectScreen from './screens/ProjectScreen'
import Setup from './screens/Setup'
import Snap from './screens/Snap'
import { IconHome, IconRooms } from './components/icons'

type Try = { product: SimilarProduct; all: SimilarProduct[] }
type View = { name: 'home' } | { name: 'rooms' } | { name: 'setup' } | { name: 'snap' }
  | { name: 'room'; id: string; action?: QuickAction; tryOn?: Try }

export default function App() {
  const [user, setUser] = useState<string | null>(null)
  const [checking, setChecking] = useState(true)
  const [view, setView] = useState<View>({ name: 'home' })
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
  if (view.name === 'setup') return <Setup options={options} onCancel={() => setView({ name: 'home' })} onCreated={id => setView({ name: 'room', id })} />
  if (view.name === 'snap') return <Snap onClose={() => setView({ name: 'home' })} onNewRoom={() => setView({ name: 'setup' })}
                                         onTry={(id, product, all) => setView({ name: 'room', id, tryOn: { product, all } })} />
  if (view.name === 'room') return <div className="app"><ProjectScreen projectId={view.id} action={view.action} tryOn={view.tryOn} onBack={() => setView({ name: 'home' })} /></div>

  const logout = () => { if (confirm(`Log out ${user}?`)) { clearCode(); setUser(null); setView({ name: 'home' }) } }
  return (
    <div className="app">
      {view.name === 'home'
        ? <Home user={user} options={options} onLogout={logout} onNew={() => setView({ name: 'setup' })}
                onOpen={(id, action) => setView({ name: 'room', id, action })} onAllRooms={() => setView({ name: 'rooms' })} onSnap={() => setView({ name: 'snap' })} />
        : <Projects options={options} onOpen={id => setView({ name: 'room', id })} onNew={() => setView({ name: 'setup' })} />}
      <nav className="nav" aria-label="Main">
        <button className={view.name === 'home' ? 'on' : ''} onClick={() => setView({ name: 'home' })}><IconHome /><span>Home</span></button>
        <button className={view.name === 'rooms' ? 'on' : ''} onClick={() => setView({ name: 'rooms' })}><IconRooms /><span>My rooms</span></button>
      </nav>
    </div>
  )
}
