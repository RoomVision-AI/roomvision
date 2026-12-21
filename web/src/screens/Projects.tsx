import { useEffect, useState } from 'react'
import { amd, api, label, media, type Options, type ProjectSummary } from '../api'
import { IconPlus } from '../components/icons'

export default function Projects({ options, onOpen, onNew }: { options?: Options; onOpen: (id: string) => void; onNew: () => void }) {
  const [items, setItems] = useState<ProjectSummary[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => { api.projects().then(setItems).catch(e => setError(e.message)) }, [])

  return (
    <main className="page">
      <h2 className="page-title">Your rooms</h2>
      {error && <p className="error">{error}</p>}
      {items?.length === 0 && <p className="mist lead">Start with the room you want to change. We ask four quick questions, then you take a photo.</p>}
      <div className="room-list">
        {items?.map(p => (
          <button key={p.id} className="room-card" onClick={() => onOpen(p.id)}>
            {p.cover_url ? <img src={media(p.cover_url)} alt="" /> : <div className="room-card-empty" />}
            <div className="room-card-text">
              <span className="room-card-name">{p.name}</span>
              <span className="facts">
                {[label(options?.room_types, p.room_type), label(options?.styles, p.style_code), p.budget_amd ? amd(p.budget_amd) : '']
                  .filter(Boolean).map(f => <span key={f}>{f}</span>)}
              </span>
            </div>
          </button>
        ))}
      </div>
      <button className="primary wide new-room" onClick={onNew}><IconPlus /> New room</button>
    </main>
  )
}
