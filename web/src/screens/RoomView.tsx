import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { amd, api, fitLine, media, shortName, trueScaleBox, type Photo, type PlacedPiece, type Product, type RenderInfo } from '../api'
import BudgetMeter from '../components/BudgetMeter'
import { IconArrows, IconBack, IconClose, IconCompare, IconExternal, IconFlip, IconGrid, IconNext, IconRoller, IconRuler, IconSparkle, IconTrash, IconUndo } from '../components/icons'
import { PAINTS } from '../components/paints'
import type { QuickAction } from './Home'
import FurniturePicker from './FurniturePicker'

type Tool = 'furniture' | 'paint' | 'measure'
interface Preview { url: string; info: RenderInfo; x: number; y: number; flip: boolean }
interface Point { x: number; y: number }
const DOORS = [200, 210, 220]

export default function RoomView({ projectId, roomType, styleCode, budget, roomSize, photo, action, tryOn, photoCount, onNextPhoto, addPhoto, onSaved, onPhotoChange }: {
  projectId: string; roomType: string | null; styleCode: string | null; budget: number | null
  roomSize: { length: number; width: number } | null
  photo: Photo; action?: QuickAction; tryOn?: { product: Product; all: Product[] }; photoCount: number; onNextPhoto: () => void; addPhoto: ReactNode
  onSaved: () => void; onPhotoChange: (p: Photo) => void
}) {
  const [photoLost, setPhotoLost] = useState(false)
  const [tool, setTool] = useState<Tool>(action === 'paint' ? 'paint' : action === 'measure' ? 'measure' : 'furniture')
  const [doorTop, setDoorTop] = useState<number | null>(null)
  const [doorCm, setDoorCm] = useState(200)
  const [siblings, setSiblings] = useState<Product[]>([])
  const [product, setProduct] = useState<Product | null>(null)
  const [picking, setPicking] = useState(action === 'choose')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [drag, setDrag] = useState<Point | null>(null)
  const [paint, setPaint] = useState(PAINTS[4])
  const [paintLayers, setPaintLayers] = useState(photo.paint_layers)
  const [version, setVersion] = useState(0)
  const [spent, setSpent] = useState(0)
  const [compare, setCompare] = useState(action === 'compare')
  const [cut, setCut] = useState(50)
  const [busy, setBusy] = useState(false)
  const [toast, setToast] = useState('')
  const [error, setError] = useState('')
  const [round, setRound] = useState(0)
  const [seen, setSeen] = useState<string[]>([])   // every piece suggested in this room, so new sets don't repeat
  const [furnishing, setFurnishing] = useState(false)
  const [pieces, setPieces] = useState<PlacedPiece[]>([])      // furniture already in this photo
  const [editing, setEditing] = useState<PlacedPiece | null>(null)   // the saved piece being moved or swapped
  const stageRef = useRef<HTMLDivElement>(null)
  const started = useRef(false)

  const cal = photo.calibration
  const measured = cal.method === 'reference_object'
  const loadSpent = useCallback(() => api.checklist(projectId).then(c => setSpent(c.total_amd)).catch(() => {}), [projectId])
  useEffect(() => { loadSpent() }, [loadSpent])
  const loadPieces = useCallback(() => api.pieces(photo.id).then(setPieces).catch(() => {}), [photo.id])
  useEffect(() => { loadPieces() }, [loadPieces])
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview.url) }, [preview])
  useEffect(() => { if (!toast) return; const t = setTimeout(() => setToast(''), 3200); return () => clearTimeout(t) }, [toast])

  const sceneUrl = media(`${photo.scene_url}?v=${version}`)
  const src = (!drag && preview) ? preview.url : sceneUrl
  const pct = (v: number, of: number) => `${(v / of) * 100}%`

  function toPhoto(cx: number, cy: number): Point {
    const r = stageRef.current!.getBoundingClientRect()
    return { x: Math.min(Math.max(((cx - r.left) / r.width) * photo.width_px, 0), photo.width_px),
             y: Math.min(Math.max(((cy - r.top) / r.height) * photo.height_px, 0), photo.height_px) }
  }

  async function place(x: number, y: number, flip: boolean, item: Product | null = product) {
    if (!item) return
    setBusy(true); setError('')
    try { const { url, info } = await api.preview(photo.id, item.id, x, y, flip, editing?.item_id); setPreview({ url, info, x, y, flip }) }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  const canDrag = tool === 'furniture' && !!product && !busy && !compare
  function down(e: React.PointerEvent) {
    if (!canDrag) return
    stageRef.current?.setPointerCapture(e.pointerId)
    setError(''); setDrag(toPhoto(e.clientX, e.clientY))
  }
  function move(e: React.PointerEvent) { if (drag) setDrag(toPhoto(e.clientX, e.clientY)) }
  async function up() {
    if (!drag) return
    const { x, y } = drag
    setDrag(null)
    await place(x, y, preview?.flip ?? false)
  }

  async function tap(e: React.MouseEvent) {
    if (busy || canDrag || compare) return
    const { x, y } = toPhoto(e.clientX, e.clientY)
    setError('')
    if (tool === 'measure') {
      if (doorTop === null) { setDoorTop(y); return }
      setBusy(true)
      try {
        onPhotoChange(await api.calibrate(photo.id, doorTop, y, doorCm))
        setToast('Measured: sizes are now exact')
        setVersion(v => v + 1); setTool('furniture')
      } catch (err) { setError((err as Error).message) }
      finally { setBusy(false); setDoorTop(null) }
      return
    }
    if (tool === 'paint') {
      setBusy(true)
      try { const r = await api.paint(photo.id, x, y, paint.hex, paint.name); setPaintLayers(r.paint_layers); setPreview(null); setVersion(v => v + 1) }
      catch (err) { setError((err as Error).message) }
      finally { setBusy(false) }
      return
    }
    const hit = pieceAt(x, y)
    if (hit) { selectPiece(hit); return }
    setPicking(true)
  }

  // Which saved piece is under the finger? Front-most (lowest in the photo) wins.
  function pieceAt(x: number, y: number): PlacedPiece | null {
    let best: PlacedPiece | null = null
    for (const p of pieces) {
      const box = trueScaleBox(cal, p.product, p.y)
      if (!box) continue
      const inside = Math.abs(x - p.x) <= box.width / 2 && y >= p.y - box.height && y <= p.y + photo.height_px * 0.02
      if (inside && (!best || p.y > best.y)) best = p
    }
    return best
  }

  async function selectPiece(p: PlacedPiece) {
    setEditing(p); setProduct(p.product); setCompare(false)
    api.products({ category: p.product.category }).then(setSiblings).catch(() => setSiblings([p.product]))
    setBusy(true); setError('')
    try { const { url, info } = await api.preview(photo.id, p.product.id, p.x, p.y, p.flip, p.item_id); setPreview({ url, info, x: p.x, y: p.y, flip: p.flip }) }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  function closeEdit() { setEditing(null); setPreview(null); setProduct(null) }

  async function removePiece() {
    if (!editing) { setPreview(null); setProduct(null); return }
    setBusy(true)
    try { await api.removeItem(editing.item_id); setToast('Removed'); closeEdit(); setVersion(v => v + 1); loadSpent(); loadPieces(); onSaved() }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function save() {
    if (!preview || !product) return
    setBusy(true); setError('')
    try {
      if (editing) {
        await api.movePiece(editing.item_id, product.id, preview.x, preview.y, preview.flip)
        setToast('Saved'); setEditing(null)
      } else {
        await api.saveRender(photo.id, product.id, preview.x, preview.y, preview.flip)
        setToast('Added to your room')
      }
      setPreview(null); setProduct(null); setVersion(v => v + 1); loadSpent(); loadPieces(); onSaved()
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  // One tap: the app chooses a set for this room (type, style, budget left) and places it.
  async function furnishMe() {
    setBusy(true); setFurnishing(true); setError(''); setCompare(false); setTool('furniture')
    try {
      const r = await api.furnish(photo.id, round, seen)
      const ids = r.pieces.map(p => p.product_id)
      setSeen(ids.every(id => seen.includes(id)) ? ids : [...seen, ...ids].slice(-400))
      setRound(round + 1)
      setToast(`${r.pieces.length} ${r.pieces.length === 1 ? 'piece' : 'pieces'} for ${amd(r.set_amd)}`)
      setPreview(null); setProduct(null); setEditing(null); setVersion(v => v + 1); loadSpent(); loadPieces(); onSaved()
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false); setFurnishing(false) }
  }
  useEffect(() => { if (action === 'furnish' && !started.current) { started.current = true; furnishMe() } }, [])  // eslint-disable-line react-hooks/exhaustive-deps
  // came from "Snap a piece": show the chosen product in the room straight away, in the middle of the floor
  useEffect(() => {
    if (!tryOn || started.current) return
    started.current = true
    setProduct(tryOn.product); setSiblings(tryOn.all.filter(p => p.placeable))
    place(photo.width_px / 2, photo.height_px * 0.86, false, tryOn.product)
    setToast('Drag it where it should go')
  }, [])  // eslint-disable-line react-hooks/exhaustive-deps

  async function paintAction(kind: 'undo' | 'clear') {
    setBusy(true)
    try { const r = kind === 'undo' ? await api.undoPaint(photo.id) : await api.clearPaint(photo.id); setPaintLayers(r.paint_layers); setVersion(v => v + 1) }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  function cycle(step: number) {
    if (!product || siblings.length < 2) return
    const i = siblings.findIndex(p => p.id === product.id)
    const next = siblings[(i + step + siblings.length) % siblings.length]
    setProduct(next)
    if (preview) place(preview.x, preview.y, preview.flip, next)
  }

  function chooseTool(t: Tool) {
    setCompare(false); setDoorTop(null); if (t !== 'furniture') setEditing(null)
    setTool(tool === t && t !== 'furniture' ? 'furniture' : t)
    if (t !== 'furniture') setPreview(null)
  }

  // before / after slider
  function slide(e: React.PointerEvent) {
    if (e.type === 'pointerdown') (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
    else if (!(e.buttons & 1) && e.pointerType === 'mouse') return
    const r = stageRef.current!.getBoundingClientRect()
    setCut(Math.min(100, Math.max(0, ((e.clientX - r.left) / r.width) * 100)))
  }

  const ghost = drag && product ? trueScaleBox(cal, product, drag.y) : null
  const fit = product?.size_cm ? fitLine(product.size_cm.width, roomSize) : null
  const distance = ghost?.distance ?? preview?.info.distance_m
  const hint = compare ? '' : busy ? (furnishing ? 'Choosing for you…' : tool === 'paint' ? 'Painting…' : 'Placing…')
    : tool === 'measure' ? (doorTop === null ? 'Tap the top of a door' : 'Now tap its bottom')
    : tool === 'paint' ? 'Tap a wall'
    : drag ? (ghost ? 'Let go' : 'Lower, onto the floor')
    : product ? (preview ? 'Drag to move' : 'Drag it onto the floor') : ''

  if (photoLost) return (
    <section className="room">
      <div className="photo-lost">
        <h2>This photo didn't survive</h2>
        <p>It was taken before the server kept photos safely. Add it again and everything works as before.</p>
        {addPhoto}
      </div>
    </section>
  )

  return (
    <section className="room">
      <div ref={stageRef} className={`stage ${busy ? 'busy' : ''} ${canDrag ? 'draggable' : ''}`}
           onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={() => setDrag(null)} onClick={tap}>
        <img src={src} alt="Your room" draggable={false} onError={() => { fetch(media(photo.image_url)).then(r => { if (r.status === 404) setPhotoLost(true) }).catch(() => {}) }} />
        {drag && <div className="horizon" style={{ top: pct(cal.horizon_y, photo.height_px) }} />}
        {ghost && product?.cutout_url && (
          <img className="ghost" src={media(product.cutout_url)} alt="" draggable={false}
               style={{ left: pct(drag!.x - ghost.width / 2, photo.width_px), top: pct(drag!.y - ghost.height, photo.height_px),
                        width: pct(ghost.width, photo.width_px), height: pct(ghost.height, photo.height_px),
                        transform: preview?.flip ? 'scaleX(-1)' : undefined }} />
        )}
        {doorTop !== null && <div className="marker" style={{ top: pct(doorTop, photo.height_px) }} />}
        <div className="overlay top-left" aria-live="polite" hidden={!hint || !!toast}>{hint}</div>
        {toast && <div className="toast" role="status">{toast}</div>}
        {product?.size_cm && distance !== undefined && tool === 'furniture' && !compare && (
          <div className="overlay bottom-left measures"><span>{product.size_cm.width} cm</span><span>{distance.toFixed(1)} m away</span></div>
        )}
        {!measured && tool === 'furniture' && !product && !compare && !toast && (
          <button className="overlay top-right-chip" onClick={e => { e.stopPropagation(); chooseTool('measure') }}>Estimated scale</button>
        )}
        {tool === 'furniture' && !product && !compare && !drag && pieces.map(p => {
          const box = trueScaleBox(cal, p.product, p.y)
          if (!box) return null
          return (
            <button key={p.item_id} className="price-tag" style={{ left: pct(p.x, photo.width_px), top: pct(Math.max(p.y - box.height, 0), photo.height_px) }}
                    onClick={e => { e.stopPropagation(); selectPiece(p) }} aria-label={`${shortName(p.product.name)}, ${amd(p.product.price_amd)}`}>
              {amd(p.product.price_amd)}
            </button>
          )
        })}
        {compare && (
          <div className="compare" style={{ '--cut': `${cut}%` } as React.CSSProperties} onPointerDown={slide} onPointerMove={slide}
               role="slider" aria-label="Before and after" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(cut)} tabIndex={0}
               onKeyDown={e => { if (e.key === 'ArrowLeft') setCut(c => Math.max(0, c - 5)); if (e.key === 'ArrowRight') setCut(c => Math.min(100, c + 5)) }}>
            <img src={media(photo.image_url)} alt="Before" draggable={false} />
            <img className="after" src={sceneUrl} alt="After" draggable={false} />
            <span className="divider" /><span className="handle"><IconArrows /></span>
            <span className="lbl l">Before</span><span className="lbl r">After</span>
          </div>
        )}
      </div>

      <div className="action-row">
        <button className={`act ${tool === 'furniture' && !compare ? 'on' : ''}`} onClick={() => { chooseTool('furniture'); setPicking(true) }}><span className="ring"><IconGrid /></span>Furniture</button>
        <button className={`act ${tool === 'paint' && !compare ? 'on' : ''}`} onClick={() => chooseTool('paint')}><span className="ring"><IconRoller /></span>Walls</button>
        <button className={`act ${tool === 'measure' && !compare ? 'on' : ''}`} onClick={() => chooseTool('measure')}><span className="ring"><IconRuler /></span>Measure</button>
        <button className={`act ${compare ? 'on' : ''}`} onClick={() => { setPreview(null); setProduct(null); setEditing(null); setDoorTop(null); setCompare(!compare) }}><span className="ring"><IconCompare /></span>Compare</button>
      </div>

      {tool === 'furniture' && !product && !compare && (
        <div className="panel">
          {pieces.length > 0 && <>
            <div className="panel-title">In this room <span>{amd(pieces.reduce((t, p) => t + (p.product.price_amd ?? 0), 0))}</span></div>
            <div className="in-room">
              {pieces.map(p => (
                <div key={p.item_id} className="in-room-card">
                  <button className="in-room-main" onClick={() => selectPiece(p)}>
                    <span className="in-room-pic">{p.product.cutout_url && <img src={media(p.product.cutout_url)} alt="" />}</span>
                    <span className="in-room-name">{shortName(p.product.name)}</span>
                    <span className="in-room-price">{amd(p.product.price_amd)}</span>
                  </button>
                  <a className="buy" href={p.product.product_url} target="_blank" rel="noreferrer">Buy at {p.product.store} <IconExternal /></a>
                </div>
              ))}
            </div>
          </>}
          <BudgetMeter spent={spent} trying={0} budget={budget} />
          <button className="primary furnish" onClick={furnishMe} disabled={busy}>
            <IconSparkle /> {round === 0 ? 'Furnish it for me' : 'Show another set'}
          </button>
          <div className="panel-title"><span>{photoCount > 1 ? `${photoCount} photos of this room` : 'Another angle?'}</span>
            <span style={{ display: 'flex', gap: 8 }}>{photoCount > 1 && <button className="small" style={{ minHeight: 36, fontSize: 13.5 }} onClick={onNextPhoto}>Next photo</button>}{addPhoto}</span>
          </div>
        </div>
      )}

      {tool === 'furniture' && product && (
        <div className="panel">
          {editing && <div className="panel-title">Change this piece <button className="circle" style={{ width: 36, height: 36, boxShadow: 'none', border: '1px solid var(--line)' }} onClick={closeEdit} aria-label="Close"><IconClose /></button></div>}
          <div className="product-card">
            <div className="pic">{product.cutout_url && <img src={media(product.cutout_url)} alt="" />}</div>
            <button className="info" onClick={() => setPicking(true)}>
              <span className="p-name">{shortName(product.name)}</span>
              <span className="p-store">{product.store}</span>
              <span className="p-price">{amd(product.price_amd)}</span>
              {fit && <span className={`fit ${fit.ok ? 'ok' : 'no'}`}>{fit.ok ? '✓ Fits your room' : '✕ Too wide'}</span>}
            </button>
          </div>
          <div className="store-row">
            <a className="buy" href={product.product_url} target="_blank" rel="noreferrer">Buy at {product.store} <IconExternal /></a>
          </div>
          <BudgetMeter spent={spent - (editing?.product.price_amd ?? 0)} trying={product.price_amd ?? 0} budget={budget} />
          <div className="actions">
            <button className="circle" onClick={() => cycle(-1)} disabled={busy || siblings.length < 2} aria-label="Previous"><IconBack /></button>
            <button className="circle" onClick={() => cycle(1)} disabled={busy || siblings.length < 2} aria-label="Next"><IconNext /></button>
            <button className="circle" onClick={() => preview && place(preview.x, preview.y, !preview.flip)} disabled={busy || !preview} aria-label="Flip"><IconFlip /></button>
            <button className="circle" onClick={removePiece} disabled={busy} aria-label="Remove"><IconTrash /></button>
            <button className="primary" onClick={save} disabled={busy || !preview}>{editing ? 'Done' : 'Add'}</button>
          </div>
        </div>
      )}

      {tool === 'paint' && (
        <div className="panel">
          <div className="panel-title">Wall colour <span>{paint.name}</span></div>
          <div className="swatches" role="radiogroup" aria-label="Wall colour">
            {PAINTS.map(p => (
              <button key={p.hex} role="radio" aria-checked={paint.hex === p.hex} aria-label={p.name}
                      className={`swatch ${paint.hex === p.hex ? 'on' : ''}`} style={{ background: p.hex }} onClick={() => setPaint(p)} />
            ))}
          </div>
          <div className="panel-row">
            <button onClick={() => paintAction('undo')} disabled={busy || !paintLayers}><IconUndo /> Undo</button>
            <button onClick={() => paintAction('clear')} disabled={busy || !paintLayers}><IconTrash /> Clear</button>
          </div>
        </div>
      )}

      {tool === 'measure' && (
        <div className="panel">
          <div className="panel-title">Exact sizes <span>optional</span></div>
          <p className="mist" style={{ fontWeight: 600, fontSize: 14.5 }}>Tap the top of a door, then its bottom.</p>
          <div className="chip-grid" role="radiogroup" aria-label="Door height">
            {DOORS.map(d => <button key={d} role="radio" aria-checked={doorCm === d} className={`chip ${doorCm === d ? 'on' : ''}`} onClick={() => setDoorCm(d)}>{d} cm door</button>)}
          </div>
        </div>
      )}

      {compare && (
        <div className="panel">
          <div className="panel-title">Before and after <span>drag the slider</span></div>
          <button className="primary furnish" onClick={furnishMe} disabled={busy}><IconSparkle /> {round === 0 ? 'Furnish it for me' : 'Show another set'}</button>
        </div>
      )}

      {error && <p className="error pad">{error}</p>}

      {picking && <FurniturePicker roomType={roomType} styleCode={styleCode} roomSize={roomSize} onClose={() => setPicking(false)}
                                   onPick={(p, list) => { setProduct(p); setSiblings(list); setPicking(false); setTool('furniture'); setCompare(false); if (preview) place(preview.x, preview.y, preview.flip, p) }} />}
    </section>
  )
}
