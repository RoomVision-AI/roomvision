import { useEffect, useRef, useState } from 'react'
import { amd, api, media, shortName, type Category, type ProjectSummary, type SimilarProduct } from '../api'
import { IconBack, IconCamera, IconClose, IconExternal, IconGallery, IconPlus, IconSofa } from '../components/icons'

type Box = { x0: number; y0: number; x1: number; y1: number }
const WHOLE: Box = { x0: 0.08, y0: 0.08, x1: 0.92, y1: 0.92 }

/** Snap a piece you like: a photo of furniture anywhere -> the most alike real products, ready to try in your room. */
export default function Snap({ onClose, onTry, onNewRoom }: {
  onClose: () => void
  onTry: (roomId: string, product: SimilarProduct, all: SimilarProduct[]) => void
  onNewRoom: () => void
}) {
  const [file, setFile] = useState<File | null>(null)
  const [url, setUrl] = useState<string | null>(null)
  const [box, setBox] = useState<Box>(WHOLE)
  const [cats, setCats] = useState<Category[]>([])
  const [cat, setCat] = useState<string | null>(null)
  const [results, setResults] = useState<SimilarProduct[] | null>(null)
  const [method, setMethod] = useState<'ai' | 'colour' | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [room, setRoom] = useState<ProjectSummary | null | undefined>(undefined)
  const start = useRef<{ x: number; y: number } | null>(null)
  const frame = useRef<HTMLDivElement>(null)

  useEffect(() => { api.categories().then(setCats).catch(() => {}) }, [])
  useEffect(() => { api.projects().then(r => setRoom(r.find(p => p.photos > 0) ?? null)).catch(() => setRoom(null)) }, [])
  useEffect(() => {
    if (!file) { setUrl(null); return }
    const u = URL.createObjectURL(file); setUrl(u); setBox(WHOLE); setResults(null)
    return () => URL.revokeObjectURL(u)
  }, [file])

  // drag on the photo to draw the box around the piece
  const at = (e: React.PointerEvent) => {
    const r = frame.current!.getBoundingClientRect()
    return { x: Math.min(Math.max((e.clientX - r.left) / r.width, 0), 1), y: Math.min(Math.max((e.clientY - r.top) / r.height, 0), 1) }
  }
  function down(e: React.PointerEvent) { frame.current!.setPointerCapture(e.pointerId); start.current = at(e) }
  function move(e: React.PointerEvent) {
    if (!start.current) return
    const p = at(e), s = start.current
    if (Math.abs(p.x - s.x) + Math.abs(p.y - s.y) < 0.03) return
    setBox({ x0: Math.min(s.x, p.x), y0: Math.min(s.y, p.y), x1: Math.max(s.x, p.x), y1: Math.max(s.y, p.y) })
  }
  function up() { start.current = null }

  async function find() {
    if (!file) return
    setBusy(true); setError('')
    try { const r = await api.similar(file, box, cat); setResults(r.results); setMethod(r.method) }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  const pickInput = (camera: boolean) => (
    <input type="file" accept="image/*" hidden {...(camera ? { capture: 'environment' as const } : {})}
           onChange={e => { const f = e.target.files?.[0]; if (f) setFile(f) }} />
  )

  return (
    <div className="flow snap">
      <div className="flow-top">
        <button className="circle" onClick={() => (file ? setFile(null) : onClose())} aria-label="Back"><IconBack /></button>
        <h1>Snap a piece</h1>
        <button className="circle" onClick={onClose} aria-label="Close"><IconClose /></button>
      </div>

      <h2 className="flow-title">{!file ? 'Seen something you like?' : results ? 'Most alike in Armenian stores' : 'Box the piece'}</h2>

      <div>
        {!file && <>
          <p className="mist snap-lead">A sofa in a café, at a friend's, on Instagram. We find the real ones you can buy here.</p>
          <div className="upload-cards">
            <label className="upload-card"><span className="badge"><IconCamera /></span><span className="dashed"><IconPlus /> Camera</span>{pickInput(true)}</label>
            <label className="upload-card"><span className="badge"><IconGallery /></span><span className="dashed"><IconPlus /> Gallery</span>{pickInput(false)}</label>
          </div>
        </>}

        {file && url && <>
          <div ref={frame} className={`snap-photo ${results ? 'small' : ''}`} onPointerDown={down} onPointerMove={move} onPointerUp={up}>
            <img src={url} alt="Your photo" draggable={false} />
            <div className="snap-box" style={{ left: `${box.x0 * 100}%`, top: `${box.y0 * 100}%`, width: `${(box.x1 - box.x0) * 100}%`, height: `${(box.y1 - box.y0) * 100}%` }} />
          </div>
          {!results && <p className="mist snap-hint">Drag around the piece</p>}

          {!results && cats.length > 0 && (
            <div className="chip-grid snap-cats">
              <button className={`chip ${cat === null ? 'on' : ''}`} onClick={() => setCat(null)}>Any</button>
              {cats.map(c => <button key={c.slug} className={`chip ${cat === c.slug ? 'on' : ''}`} onClick={() => setCat(c.slug)}>{c.name}</button>)}
            </div>
          )}
        </>}

        {error && <p className="error">{error}</p>}

        {results && results.length === 0 && <p className="mist" style={{ marginTop: 14 }}>Nothing like it yet. Try another type, or a tighter box.</p>}
        {results && results.length > 0 && <>
          <p className="mist snap-how">{method === 'ai' ? 'Matched by AI' : 'Matched by colour and shape'}</p>
          <div className="catalog">
            {results.map(p => (
              <div key={p.id} className="product snap-result">
                <div className="product-photo">{p.cutout_url ? <img src={media(p.cutout_url)} alt="" loading="lazy" /> : <IconSofa />}</div>
                <span className="p-name">{shortName(p.name)}</span>
                <span className="p-store">{p.store}{p.size_cm ? ` · ${p.size_cm.width} cm` : ''}</span>
                <span className="p-price">{amd(p.price_amd)}</span>
                <span className="tag">{p.alike_percent}% alike</span>
                <div className="snap-buttons">
                  {room && p.placeable && <button className="primary small" onClick={() => onTry(room.id, p, results)}>Try in my room</button>}
                  <a className="buy" href={p.product_url} target="_blank" rel="noreferrer">{p.store} <IconExternal /></a>
                </div>
              </div>
            ))}
          </div>
          {room === null && <button className="button accent snap-new" onClick={onNewRoom}>Add your room to try them</button>}
        </>}
      </div>

      {file && (
        <div className="flow-bottom">
          {results
            ? <button className="button continue" onClick={() => setResults(null)}>Change the box</button>
            : <button className="primary continue" disabled={busy} onClick={find}>{busy ? 'Looking…' : 'Find it'}</button>}
        </div>
      )}
    </div>
  )
}
