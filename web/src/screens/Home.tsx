import { useEffect, useState } from 'react'
import { amd, api, label, media, type Options, type ProjectSummary } from '../api'
import { IconBag, IconCamera, IconChevron, IconCompare, IconGrid, IconRoller, IconRuler, IconSofa, IconSparkle } from '../components/icons'

export type QuickAction = 'furnish' | 'choose' | 'paint' | 'measure' | 'list' | 'compare'

const ACTIONS: { code: QuickAction; label: string; icon: () => React.JSX.Element }[] = [
  { code: 'furnish', label: 'Furnish\nfor me', icon: IconSparkle },
  { code: 'choose', label: 'Choose\nfurniture', icon: IconGrid },
  { code: 'paint', label: 'Colour\nwalls', icon: IconRoller },
  { code: 'measure', label: 'Measure\nthe room', icon: IconRuler },
  { code: 'compare', label: 'Before\n& after', icon: IconCompare },
  { code: 'list', label: 'Shopping\nlist', icon: IconBag },
]

/** Home: one big way in ("Try"), the app's tools as tiles, and your rooms. */
export default function Home({ user, options, onLogout, onNew, onOpen, onAllRooms, onSnap }: {
  user: string; options?: Options; onLogout: () => void; onNew: () => void; onSnap: () => void
  onOpen: (id: string, action?: QuickAction) => void; onAllRooms: () => void
}) {
  const [rooms, setRooms] = useState<ProjectSummary[] | null>(null)
  const [broken, setBroken] = useState<Set<string>>(new Set())
  const markBroken = (u: string) => setBroken(b => new Set(b).add(u))
  useEffect(() => { api.projects().then(setRooms).catch(() => setRooms([])) }, [])
  const latest = rooms?.find(r => r.photos > 0)

  return (
    <main className="page">
      <div className="page-top">
        <button className="circle" onClick={onLogout} aria-label={`Log out ${user}`} style={{ fontWeight: 800, textTransform: 'uppercase', color: 'var(--accent)' }}>{user[0]}</button>
      </div>
      <h1 className="big-title">Home</h1>

      <button className="hero" onClick={onNew}>
        {latest?.cover_url && !broken.has(latest.cover_url)
          ? <img className="hero-photo" src={media(latest.cover_url)} alt="" onError={() => markBroken(latest.cover_url!)} />
          : <div className="hero-art"><IconSofa /></div>}
        <div className="hero-body">
          <div><h3>Furnish a new room</h3><p>Real Armenian furniture, true to size</p></div>
          <span className="button accent try">Try <IconChevron /></span>
        </div>
      </button>

      <button className="hero snap-card" onClick={onSnap}>
        <span className="snap-icon"><IconCamera /></span>
        <span><h3>Snap a piece you like</h3><p>Photo of any sofa or chair, we find it in Armenian stores</p></span>
      </button>

      <div className="section-head"><h2>Quick actions</h2></div>
      <div className="quick">
        {ACTIONS.map(a => (
          <button key={a.code} className="qa" onClick={() => (latest ? onOpen(latest.id, a.code) : onNew())}>
            <a.icon /><span style={{ whiteSpace: 'pre-line' }}>{a.label}</span>
          </button>
        ))}
      </div>

      {!!rooms?.length && <>
        <div className="section-head"><h2>Your rooms</h2><button onClick={onAllRooms}>See all</button></div>
        <div className="carousel">
          {rooms.map(r => (
            <button key={r.id} className="room-tile" onClick={() => onOpen(r.id)}>
              {r.cover_url && !broken.has(r.cover_url) ? <img src={media(r.cover_url)} alt="" onError={() => markBroken(r.cover_url!)} /> : <div className="room-tile-empty" />}
              <div className="room-tile-text">
                <span className="room-tile-name">{r.name}</span>
                <span className="p-store">{[label(options?.styles, r.style_code), r.budget_amd ? amd(r.budget_amd) : ''].filter(Boolean).join(' · ')}</span>
              </div>
            </button>
          ))}
        </div>
      </>}
    </main>
  )
}
