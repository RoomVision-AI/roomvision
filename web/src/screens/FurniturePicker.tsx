import { useEffect, useState } from 'react'
import { amd, api, fitLine, media, shortName, type Category, type Product } from '../api'
import { IconClose } from '../components/icons'

const PRICES = [0, 200000, 300000, 500000, 1000000]

export default function FurniturePicker({ roomType, styleCode, roomSize, onPick, onClose }: {
  roomType: string | null; styleCode: string | null; roomSize?: { length: number; width: number } | null
  onPick: (p: Product, list: Product[]) => void; onClose: () => void
}) {
  const [cats, setCats] = useState<Category[] | null>(null)
  const [cat, setCat] = useState<string | null>(null)
  const [items, setItems] = useState<Product[] | null>(null)
  const [maxPrice, setMaxPrice] = useState(0)
  const [error, setError] = useState('')

  useEffect(() => {
    api.categories(roomType).then(c => { setCats(c); setCat(c[0]?.slug ?? null) }).catch(e => setError(e.message))
  }, [roomType])
  useEffect(() => {
    if (!cat) return
    setItems(null)
    api.products({ category: cat, max_price: maxPrice || undefined }).then(setItems).catch(e => setError(e.message))
  }, [cat, maxPrice])

  // the tag only helps when it singles some products out (Vega calls almost everything "modern")
  const matching = styleCode && items ? items.filter(p => p.styles.includes(styleCode)).length : 0
  const styleTagHelps = !!styleCode && !!items && matching > 0 && matching < items.length / 2

  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <div className="sheet" role="dialog" aria-label="Choose furniture" onClick={e => e.stopPropagation()}>
        <div className="grabber" />
        <div className="sheet-head">
          <span />
          <h2>Choose furniture</h2>
          <button className="circle" onClick={onClose} aria-label="Close"><IconClose /></button>
        </div>
        <div className="tabs-u" role="tablist">
          {cats?.map(c => (
            <button key={c.slug} role="tab" aria-selected={cat === c.slug} className={cat === c.slug ? 'on' : ''} onClick={() => setCat(c.slug)}>
              {c.name} <span className="count">{c.products}</span>
            </button>
          ))}
        </div>
        <div className="price-row" role="radiogroup" aria-label="Highest price">
          {PRICES.map(p => (
            <button key={p} role="radio" aria-checked={maxPrice === p} className={`chip ${maxPrice === p ? 'on' : ''}`} style={{ flex: '0 0 auto', minHeight: 38 }} onClick={() => setMaxPrice(p)}>
              {p ? `Up to ${amd(p)}` : 'Any price'}
            </button>
          ))}
        </div>
        {error && <p className="error">{error}</p>}
        {(cats === null || (cat && items === null)) && !error && <p className="mist" style={{ marginTop: 14 }}>Loading…</p>}
        {cats?.length === 0 && <p className="mist" style={{ marginTop: 14 }}>No furniture yet.</p>}
        {items?.length === 0 && <p className="mist" style={{ marginTop: 14 }}>Nothing at this price.</p>}
        <div className="catalog">
          {items?.map(p => {
            const tooWide = p.size_cm && fitLine(p.size_cm.width, roomSize ?? null)?.ok === false
            return (
              <button key={p.id} className="product" onClick={() => onPick(p, items)}>
                <div className="product-photo">{p.cutout_url && <img src={media(p.cutout_url)} alt="" loading="lazy" />}</div>
                <span className="p-name">{shortName(p.name)}</span>
                <span className="p-store">{p.store}{p.size_cm ? ` · ${p.size_cm.width} cm` : ''}</span>
                <span className="p-price">{amd(p.price_amd)}</span>
                {styleTagHelps && p.styles.includes(styleCode!) && <span className="tag">Your style</span>}
                {tooWide && <span className="tag no">Too wide</span>}
              </button>
            )
          })}
        </div>
      </div>
    </div>
  )
}
