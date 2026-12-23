import { useEffect, useState } from 'react'
import { amd, api, label, media, type Options, type ProjectSummary } from '../api'
import { IconChevron, IconPlus } from '../components/icons'

export default function Projects({ options, onOpen, onNew }: { options?: Options; onOpen: (id: string) => void; onNew: () => void }) {
  const [items, setItems] = useState<ProjectSummary[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => { api.projects().then(setItems).catch(e => setError(e.message)) }, [])

  return (
    <main className="page">
      <h1 className="big-title" style={{ marginTop: 52 }}>My rooms</h1>
      {error && <p className="error">{error}</p>}
      <div className="room-list">
        {items?.map(p => (
          <button key={p.id} className="room-row" onClick={() => onOpen(p.id)}>
            {p.cover_url ? <img src={media(p.cover_url)} alt="" /> : <div className="room-tile-empty" />}
            <div style={{ display: 'grid', gap: 2 }}>
              <span className="room-tile-name">{p.name}</span>
              <span className="p-store">{[label(options?.styles, p.style_code), p.budget_amd ? amd(p.budget_amd) : ''].filter(Boolean).join(' · ')}</span>
            </div>
            <IconChevron />
          </button>
        ))}
        <button className="primary wide" style={{ minHeight: 58 }} onClick={onNew}><IconPlus /> New room</button>
      </div>
    </main>
  )
}
