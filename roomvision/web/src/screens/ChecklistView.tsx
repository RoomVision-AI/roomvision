import { useCallback, useEffect, useState } from 'react'
import { amd, api, shortName, type Checklist } from '../api'

export default function ChecklistView({ projectId }: { projectId: string }) {
  const [list, setList] = useState<Checklist | null>(null)
  const [error, setError] = useState('')
  const load = useCallback(() => api.checklist(projectId).then(setList).catch(e => setError(e.message)), [projectId])
  useEffect(() => { load() }, [load])

  if (error) return <p className="error pad">{error}</p>
  if (!list) return <p className="mist pad">Loading</p>
  if (list.items.length === 0) return (
    <div className="empty"><h3 className="serif">Nothing to buy yet</h3><p className="mist">Add furniture to your room and it appears here with its price.</p></div>
  )
  return (
    <section className="tally">
      {list.items.map(it => (
        <div key={it.id} className={`line ${it.is_purchased ? 'done' : ''}`}>
          <input type="checkbox" checked={it.is_purchased} aria-label={`Bought ${shortName(it.name)}`}
                 onChange={async e => { await api.setPurchased(it.id, e.target.checked); load() }} />
          <div className="line-what">
            <span className="line-name">{shortName(it.name)}</span>
            <span className="mist small">
              {it.store}{it.price_checked_at ? `, price from ${new Date(it.price_checked_at).toLocaleDateString('en-GB')}` : ''}
              {it.price_is_stale ? ', confirm in store' : ''}{it.availability === 'out_of_stock' ? ', out of stock' : ''}
            </span>
            <span className="line-links">
              <a href={it.product_url} target="_blank" rel="noreferrer">View at {it.store}</a>
              <button className="ghost small" onClick={async () => { await api.removeItem(it.id); load() }}>Remove</button>
            </span>
          </div>
          <div className="line-amount">
            {amd(it.price_now_amd ?? it.price_when_added_amd)}
            {it.price_changed && <span className="was">was {amd(it.price_when_added_amd)}</span>}
          </div>
        </div>
      ))}
      <div className="sums">
        <div className="sum"><span>Still to buy</span><span>{amd(list.still_to_buy_amd)}</span></div>
        {list.budget_amd != null && <div className="sum"><span>Budget</span><span>{amd(list.budget_amd)}</span></div>}
        {!!list.over_budget_amd && <div className="sum over"><span>Over budget</span><span>{amd(list.over_budget_amd)}</span></div>}
        <div className="sum total"><span>Total</span><span>{amd(list.total_amd)}</span></div>
      </div>
    </section>
  )
}
