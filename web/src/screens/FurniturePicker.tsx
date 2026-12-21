import { useEffect, useState } from 'react'
import { amd, api, media, shortName, type Category, type Product } from '../api'

const PRICES = [0, 200000, 300000, 500000, 1000000]

export default function FurniturePicker({ roomType, styleCode, onPick, onClose }: {
  roomType: string | null; styleCode: string | null
  onPick: (p: Product, list: Product[]) => void; onClose: () => void
}) {
  const [cats, setCats] = useState<Category[] | null>(null)
  const [cat, setCat] = useState<string | null>(null)
  const [items, setItems] = useState<Product[] | null>(null)
  const [q, setQ] = useState('')
  const [maxPrice, setMaxPrice] = useState(0)
  const [error, setError] = useState('')

  useEffect(() => {
    api.categories(roomType).then(c => { setCats(c); setCat(c[0]?.slug ?? null) }).catch(e => setError(e.message))
  }, [roomType])
  useEffect(() => {
    if (!cat) return
    setItems(null)
    const t = setTimeout(() => {
      api.products({ category: cat, q: q.trim() || undefined, max_price: maxPrice || undefined }).then(setItems).catch(e => setError(e.message))
    }, 200)
    return () => clearTimeout(t)
  }, [cat, q, maxPrice])

  // the tag only helps when it singles some products out (Vega calls almost everything "modern")
  const matching = styleCode && items ? items.filter(p => p.styles.includes(styleCode)).length : 0
  const styleTagHelps = !!styleCode && !!items && matching > 0 && matching < items.length / 2

  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <div className="sheet" role="dialog" aria-label="Choose furniture" onClick={e => e.stopPropagation()}>
        <div className="grabber" />
        <div className="sheet-head">
          <h2 className="serif">Choose furniture</h2>
          <button className="ghost small" onClick={onClose}>Close</button>
        </div>
        <div className="cat-row" role="tablist">
          {cats?.map(c => (
            <button key={c.slug} role="tab" aria-selected={cat === c.slug} className={`cat ${cat === c.slug ? 'on' : ''}`} onClick={() => setCat(c.slug)}>
              {c.name}<span className="count">{c.products}</span>
            </button>
          ))}
        </div>
        <div className="search-row">
          <input placeholder="Search" value={q} onChange={e => setQ(e.target.value)} aria-label="Search by name" />
          <select value={maxPrice} onChange={e => setMaxPrice(Number(e.target.value))} aria-label="Highest price">
            {PRICES.map(p => <option key={p} value={p}>{p ? `≤ ${amd(p)}` : 'Any price'}</option>)}
          </select>
        </div>
        {error && <p className="error">{error}</p>}
        {(cats === null || (cat && items === null)) && !error && <p className="mist">Loading</p>}
        {cats?.length === 0 && <p className="mist">No furniture yet. Import a category first.</p>}
        {items?.length === 0 && <p className="mist">Nothing at this price. Try a higher one.</p>}
        <div className="catalog">
          {items?.map(p => (
            <button key={p.id} className="product" onClick={() => onPick(p, items)}>
              <div className="product-photo">{p.cutout_url && <img src={media(p.cutout_url)} alt="" loading="lazy" />}</div>
              <span className="product-name">{shortName(p.name)}</span>
              <span className="product-meta">
                <span className="price">{amd(p.price_amd)}</span>
                {p.size_cm && <span className="mist">{p.size_cm.width} cm</span>}
              </span>
              {styleTagHelps && p.styles.includes(styleCode!) && <span className="tag">Your style</span>}
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}
