import { useEffect, useState } from 'react'
import { amd, api, media, shortName, type Product } from '../api'
import { Dimension } from '../components/Measure'

const PRICES = [0, 200000, 300000, 500000]
const WIDTHS = [0, 180, 220, 260]

export default function SofaPicker({ onPick, onClose }: { onPick: (p: Product) => void; onClose: () => void }) {
  const [items, setItems] = useState<Product[] | null>(null)
  const [q, setQ] = useState('')
  const [maxPrice, setMaxPrice] = useState(0)
  const [maxWidth, setMaxWidth] = useState(0)
  const [error, setError] = useState('')

  useEffect(() => {
    const t = setTimeout(() => {
      api.products({ q: q.trim() || undefined, max_price: maxPrice || undefined, max_width_cm: maxWidth || undefined })
        .then(setItems).catch(e => setError(e.message))
    }, 250)
    return () => clearTimeout(t)
  }, [q, maxPrice, maxWidth])

  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <div className="sheet" role="dialog" aria-label="Choose a sofa" onClick={e => e.stopPropagation()}>
        <div className="grabber" />
        <div className="sheet-head">
          <h2>Sofas</h2>
          <button className="link" onClick={onClose}>Close</button>
        </div>
        <input placeholder="Search by name" value={q} onChange={e => setQ(e.target.value)} aria-label="Search by name" />
        <div className="filters">
          <select value={maxPrice} onChange={e => setMaxPrice(Number(e.target.value))} aria-label="Highest price">
            {PRICES.map(p => <option key={p} value={p}>{p ? `Up to ${amd(p)}` : 'Any price'}</option>)}
          </select>
          <select value={maxWidth} onChange={e => setMaxWidth(Number(e.target.value))} aria-label="Widest">
            {WIDTHS.map(w => <option key={w} value={w}>{w ? `Up to ${w} cm wide` : 'Any width'}</option>)}
          </select>
        </div>
        {error && <p className="error">{error}</p>}
        {items === null && <p className="quiet">Loading sofas</p>}
        {items?.length === 0 && <p className="quiet">No sofa matches. Raise the price or the width.</p>}
        <div className="catalog">
          {items?.map(p => (
            <button key={p.id} className="product" onClick={() => onPick(p)}>
              <div className="photo">
                {p.cutout_url && <img src={media(p.cutout_url)} alt="" loading="lazy" />}
                {p.size_cm && <Dimension cm={p.size_cm.width} label={p.size_is_estimate ? 'approx.' : undefined} />}
              </div>
              <span className="price">{amd(p.price_amd)}</span>
              <span className="name">{shortName(p.name)}</span>
              <span className="src">{p.store}{p.price_is_stale ? ', price may have changed' : ''}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}
