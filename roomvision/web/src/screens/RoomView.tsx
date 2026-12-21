import { useCallback, useEffect, useRef, useState } from 'react'
import { amd, api, media, shortName, trueScaleBox, type Photo, type Product, type RenderInfo } from '../api'
import BudgetMeter from '../components/BudgetMeter'
import { IconBrush, IconEye, IconFlip, IconNext, IconBack, IconRuler, IconSofa, IconTrash, IconUndo } from '../components/icons'
import { PAINTS } from '../components/paints'
import FurniturePicker from './FurniturePicker'

type Tool = 'furniture' | 'paint' | 'measure'
interface Preview { url: string; info: RenderInfo; x: number; y: number; flip: boolean }
interface Point { x: number; y: number }

export default function RoomView({ projectId, roomType, styleCode, budget, photo, onSaved, onPhotoChange }: {
  projectId: string; roomType: string | null; styleCode: string | null; budget: number | null
  photo: Photo; onSaved: () => void; onPhotoChange: (p: Photo) => void
}) {
  const [tool, setTool] = useState<Tool>('furniture')
  const [doorTop, setDoorTop] = useState<number | null>(null)
  const [doorCm, setDoorCm] = useState('200')
  const [siblings, setSiblings] = useState<Product[]>([])
  const [product, setProduct] = useState<Product | null>(null)
  const [picking, setPicking] = useState(false)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [drag, setDrag] = useState<Point | null>(null)
  const [paint, setPaint] = useState(PAINTS[1])
  const [paintLayers, setPaintLayers] = useState(photo.paint_layers)
  const [version, setVersion] = useState(0)
  const [spent, setSpent] = useState(0)
  const [before, setBefore] = useState(false)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const stageRef = useRef<HTMLDivElement>(null)

  const cal = photo.calibration
  const measured = cal.method === 'reference_object'
  const loadSpent = useCallback(() => api.checklist(projectId).then(c => setSpent(c.total_amd)).catch(() => {}), [projectId])
  useEffect(() => { loadSpent() }, [loadSpent])
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview.url) }, [preview])

  const src = before ? media(photo.image_url) : (!drag && preview) ? preview.url : media(`${photo.scene_url}?v=${version}`)
  const pct = (v: number, of: number) => `${(v / of) * 100}%`

  function toPhoto(cx: number, cy: number): Point {
    const r = stageRef.current!.getBoundingClientRect()
    return { x: Math.min(Math.max(((cx - r.left) / r.width) * photo.width_px, 0), photo.width_px),
             y: Math.min(Math.max(((cy - r.top) / r.height) * photo.height_px, 0), photo.height_px) }
  }

  async function place(x: number, y: number, flip: boolean, item: Product | null = product) {
    if (!item) return
    setBusy(true); setError('')
    try { const { url, info } = await api.preview(photo.id, item.id, x, y, flip); setPreview({ url, info, x, y, flip }) }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  const canDrag = tool === 'furniture' && !!product && !busy
  function down(e: React.PointerEvent) {
    if (!canDrag) return
    stageRef.current?.setPointerCapture(e.pointerId)
    setNote(''); setError(''); setDrag(toPhoto(e.clientX, e.clientY))
  }
  function move(e: React.PointerEvent) { if (drag) setDrag(toPhoto(e.clientX, e.clientY)) }
  async function up() {
    if (!drag) return
    const { x, y } = drag
    setDrag(null)
    await place(x, y, preview?.flip ?? false)
  }

  async function tap(e: React.MouseEvent) {
    if (busy || canDrag) return
    const { x, y } = toPhoto(e.clientX, e.clientY)
    setNote(''); setError('')
    if (tool === 'measure') {
      if (doorTop === null) { setDoorTop(y); return }
      setBusy(true)
      try {
        onPhotoChange(await api.calibrate(photo.id, doorTop, y, Number(doorCm) || 200))
        setNote('Measured. Every size in this photo is now true to scale.')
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
    setPicking(true)
  }

  async function save() {
    if (!preview || !product) return
    setBusy(true); setError('')
    try {
      await api.saveRender(photo.id, product.id, preview.x, preview.y, preview.flip)
      setNote(`${shortName(product.name)} is in your room and on your list.`)
      setPreview(null); setProduct(null); setVersion(v => v + 1); loadSpent(); onSaved()
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function paintAction(kind: 'undo' | 'clear') {
    setBusy(true)
    try { const r = kind === 'undo' ? await api.undoPaint(photo.id) : await api.clearPaint(photo.id); setPaintLayers(r.paint_layers); setVersion(v => v + 1) }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  function cycle(step: number) {
    if (!preview || !product || siblings.length < 2) return
    const i = siblings.findIndex(p => p.id === product.id)
    const next = siblings[(i + step + siblings.length) % siblings.length]
    setProduct(next); place(preview.x, preview.y, preview.flip, next)
  }

  const ghost = drag && product ? trueScaleBox(cal, product, drag.y) : null
  const distance = ghost?.distance ?? preview?.info.distance_m
  const hint = busy ? (tool === 'paint' ? 'Painting…' : 'Placing…')
    : tool === 'measure' ? (doorTop === null ? 'Tap the top of a door' : 'Now tap where the door meets the floor')
    : tool === 'paint' ? 'Tap a wall'
    : drag ? (ghost ? 'Let go to place' : 'Lower, onto the floor')
    : product ? (preview ? 'Drag to move' : 'Drag it onto the floor') : 'Tap to choose furniture'

  return (
    <section className="room">
      <div ref={stageRef} className={`stage ${busy ? 'busy' : ''} ${canDrag ? 'draggable' : ''}`}
           onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={() => setDrag(null)} onClick={tap}>
        <img src={src} alt="Your room" draggable={false} />
        {drag && <div className="horizon" style={{ top: pct(cal.horizon_y, photo.height_px) }} />}
        {ghost && product?.cutout_url && (
          <img className="ghost" src={media(product.cutout_url)} alt="" draggable={false}
               style={{ left: pct(drag!.x - ghost.width / 2, photo.width_px), top: pct(drag!.y - ghost.height, photo.height_px),
                        width: pct(ghost.width, photo.width_px), height: pct(ghost.height, photo.height_px),
                        transform: preview?.flip ? 'scaleX(-1)' : undefined }} />
        )}
        {doorTop !== null && <div className="marker" style={{ top: pct(doorTop, photo.height_px) }} />}
        <div className="overlay top-left" aria-live="polite">{hint}</div>
        <button className="overlay top-right round" aria-label="Hold to see the room before"
                onPointerDown={e => { e.stopPropagation(); setBefore(true) }} onPointerUp={() => setBefore(false)}
                onPointerLeave={() => setBefore(false)} onClick={e => e.stopPropagation()} onContextMenu={e => e.preventDefault()}>
          <IconEye />
        </button>
        {product?.size_cm && distance !== undefined && tool === 'furniture' && (
          <div className="overlay bottom-left measures">
            <span>{product.size_cm.width} cm</span><span>{distance.toFixed(1)} m away</span>
          </div>
        )}
        {!measured && tool !== 'measure' && (
          <button className="overlay bottom-right chip" onClick={e => { e.stopPropagation(); setTool('measure'); setDoorTop(null) }}>
            Estimated scale
          </button>
        )}
      </div>

      {tool === 'furniture' && product && (
        <div className="chosen">
          {preview && siblings.length > 1 && <button className="icon-btn" onClick={() => cycle(-1)} aria-label="Previous"><IconBack /></button>}
          <button className="chosen-main" onClick={() => setPicking(true)}>
            <span className="chosen-name">{shortName(product.name)}</span>
            <span className="chosen-meta">{product.store}</span>
          </button>
          <span className="price">{amd(product.price_amd)}</span>
          {preview && siblings.length > 1 && <button className="icon-btn" onClick={() => cycle(1)} aria-label="Next"><IconNext /></button>}
        </div>
      )}

      {tool === 'paint' && (
        <div className="swatches" role="radiogroup" aria-label="Wall colour">
          {PAINTS.map(p => (
            <button key={p.hex} role="radio" aria-checked={paint.hex === p.hex} className={`swatch ${paint.hex === p.hex ? 'on' : ''}`} onClick={() => setPaint(p)}>
              <span className="dot" style={{ background: p.hex }} /><span>{p.name}</span>
            </button>
          ))}
        </div>
      )}

      {tool === 'measure' && (
        <div className="measure-panel">
          <p>Tap the top of a door, then the point where it meets the floor.</p>
          <label className="inline-field">Door height <input inputMode="numeric" value={doorCm} onChange={e => setDoorCm(e.target.value.replace(/\D/g, ''))} /> cm</label>
        </div>
      )}

      <BudgetMeter spent={spent} trying={(preview || drag) && product?.price_amd ? product.price_amd : 0} budget={budget} />
      {note && <p className="note">{note}</p>}
      {error && <p className="error pad">{error}</p>}

      <div className="dock">
        {(preview || tool === 'paint') && (
          <div className="dock-actions">
            {tool === 'paint'
              ? <>
                  <button className="ghost" onClick={() => paintAction('undo')} disabled={busy || !paintLayers}><IconUndo /> Undo</button>
                  <button className="ghost" onClick={() => paintAction('clear')} disabled={busy || !paintLayers}><IconTrash /> Clear</button>
                </>
              : <>
                  <button className="ghost" onClick={() => place(preview!.x, preview!.y, !preview!.flip)} disabled={busy}><IconFlip /> Flip</button>
                  <button className="ghost" onClick={() => setPreview(null)} disabled={busy}><IconTrash /> Remove</button>
                  <button className="primary" onClick={save} disabled={busy}>Add to room</button>
                </>}
          </div>
        )}
        <nav className="tools" aria-label="Tools">
          <button className={tool === 'furniture' ? 'on' : ''} onClick={() => { setTool('furniture'); setDoorTop(null); if (!product) setPicking(true) }}><IconSofa /><span>Furniture</span></button>
          <button className={tool === 'paint' ? 'on' : ''} onClick={() => { setTool('paint'); setPreview(null); setDoorTop(null) }}><IconBrush /><span>Paint</span></button>
          <button className={tool === 'measure' ? 'on' : ''} onClick={() => { setTool('measure'); setPreview(null); setDoorTop(null) }}><IconRuler /><span>Measure</span></button>
        </nav>
      </div>

      {picking && <FurniturePicker roomType={roomType} styleCode={styleCode} onClose={() => setPicking(false)}
                                   onPick={(p, list) => { setProduct(p); setSiblings(list); setPicking(false); setTool('furniture'); if (preview) place(preview.x, preview.y, preview.flip, p) }} />}
    </section>
  )
}
