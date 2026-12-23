import { useCallback, useEffect, useState } from 'react'
import { amd, api, media, shortName, type Checklist } from '../api'
import { IconCheck } from '../components/icons'

export default function ChecklistView({ projectId, onChange }: { projectId: string; onChange?: () => void }) {
  const [list, setList] = useState<Checklist | null>(null)
  const [error, setError] = useState('')
  const load = useCallback(() => api.checklist(projectId).then(setList).catch(e => setError(e.message)), [projectId])
  useEffect(() => { load() }, [load])

  if (error) return <p className="error pad">{error}</p>
  if (!list) return <p className="mist pad">Loading…</p>
  if (list.items.length === 0) return (
    <div className="list-page"><div className="empty-card"><h3>Nothing here yet</h3><p className="mist">Furniture you add to the room shows up here.</p></div></div>
  )
  return (
    <section className="list-page">
      {list.items.map(it => (
        <div key={it.id} className={`line ${it.is_purchased ? 'done' : ''}`}>
          <div className="line-thumb"><img src={media(`/api/products/${it.product_id}/cutout`)} alt="" loading="lazy" /></div>
          <div className="line-what">
            <span className="p-name">{shortName(it.name)}</span>
            <span className="p-store">{it.store}{it.availability === 'out_of_stock' ? ' · out of stock' : ''}</span>
            <span className="line-links">
              <a href={it.product_url} target="_blank" rel="noreferrer">View in store</a>
              <button onClick={async () => { await api.removeItem(it.id); load(); onChange?.() }}>Remove</button>
            </span>
          </div>
          <div className="line-end">
            <button className={`tick ${it.is_purchased ? 'on' : ''}`} aria-pressed={it.is_purchased} aria-label={`Bought ${shortName(it.name)}`}
                    onClick={async () => { await api.setPurchased(it.id, !it.is_purchased); load() }}>{it.is_purchased && <IconCheck />}</button>
            <span className="line-amount">{amd(it.price_now_amd ?? it.price_when_added_amd)}{it.price_changed && <span className="was">was {amd(it.price_when_added_amd)}</span>}</span>
          </div>
        </div>
      ))}
      <div className="sums">
        {list.budget_amd != null && <div className="sum"><span>Budget</span><span>{amd(list.budget_amd)}</span></div>}
        <div className="sum"><span>Still to buy</span><span>{amd(list.still_to_buy_amd)}</span></div>
        {!!list.over_budget_amd && <div className="sum over"><span>Over budget</span><span>{amd(list.over_budget_amd)}</span></div>}
        <div className="sum total"><span>Total</span><span>{amd(list.total_amd)}</span></div>
      </div>
    </section>
  )
}
