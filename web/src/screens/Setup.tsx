import { useEffect, useState } from 'react'
import { amd, api, label, type Options } from '../api'
import StyleArt from '../components/StyleArt'
import { IconBack, IconBed, IconCamera, IconClose, IconDesk, IconDining, IconDoor, IconDots, IconGallery, IconHome, IconKids, IconKitchen, IconNone, IconPlus } from '../components/icons'

const ROOM_ICONS: Record<string, () => React.JSX.Element> = {
  living_room: IconHome, bedroom: IconBed, dining_room: IconDining, kitchen: IconKitchen,
  kids_room: IconKids, office: IconDesk, hallway: IconDoor, other: IconDots,
}
const BUDGETS = [300000, 500000, 800000, 1200000, 2000000, 3000000]
const SIZES = [
  { code: 'small', label: 'Small · 3 × 3 m', l: 300, w: 300 },
  { code: 'medium', label: 'Medium · 4.5 × 3.5 m', l: 450, w: 350 },
  { code: 'large', label: 'Large · 6 × 4 m', l: 600, w: 400 },
]

/** New room in four steps, all taps: photo, room, style, budget and size. */
export default function Setup({ options, onCancel, onCreated }: { options?: Options; onCancel: () => void; onCreated: (id: string) => void }) {
  const [step, setStep] = useState(0)
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<string | null>(null)
  const [roomType, setRoomType] = useState<string | null>(null)
  const [style, setStyle] = useState<string | null | undefined>(undefined)
  const [budget, setBudget] = useState<number | null>(1200000)
  const [size, setSize] = useState<string | null>('medium')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => { if (!file) { setPreview(null); return } const u = URL.createObjectURL(file); setPreview(u); return () => URL.revokeObjectURL(u) }, [file])

  async function create() {
    setBusy(true); setError('')
    const s = SIZES.find(x => x.code === size)
    try {
      const r = await api.createProject({
        name: label(options?.room_types, roomType) || 'My room', room_type: roomType ?? 'other', style_code: style ?? null,
        budget_amd: budget, length_cm: s?.l ?? null, width_cm: s?.w ?? null, height_cm: null,
      })
      if (file) await api.uploadPhoto(r.id, file)
      onCreated(r.id)
    } catch (e) { setError((e as Error).message); setBusy(false) }
  }

  const titles = ['Add your room photo', 'Which room is it?', 'Pick a style', 'Budget and size']
  const pickInput = (camera: boolean) => (
    <input type="file" accept="image/*" hidden {...(camera ? { capture: 'environment' as const } : {})} onChange={e => { const f = e.target.files?.[0]; if (f) setFile(f) }} />
  )

  return (
    <div className="flow">
      <div className="flow-top">
        <button className="circle" onClick={() => (step === 0 ? onCancel() : setStep(step - 1))} aria-label="Back"><IconBack /></button>
        <h1>New room</h1>
        <button className="circle" onClick={onCancel} aria-label="Close"><IconClose /></button>
      </div>

      <div className="stepper" aria-label={`Step ${step + 1} of 4`}>
        {titles.map((_, i) => (
          <span key={i} style={{ display: 'contents' }}>
            {i > 0 && <span className={`bar ${i <= step ? 'done' : ''}`} />}
            <span className={`dot ${i < step ? 'done' : i === step ? 'now' : ''}`}>{i === step ? `Step ${i + 1}` : i + 1}</span>
          </span>
        ))}
      </div>

      <h2 className="flow-title">{titles[step]}</h2>

      <div>
        {step === 0 && (preview
          ? <div className="picked"><img src={preview} alt="Your room" /><button onClick={() => setFile(null)}>Change</button></div>
          : <>
              <div className="upload-cards">
                <label className="upload-card"><span className="badge"><IconGallery /></span><span className="dashed"><IconPlus /> Gallery</span>{pickInput(false)}</label>
                <label className="upload-card"><span className="badge"><IconCamera /></span><span className="dashed"><IconPlus /> Camera</span>{pickInput(true)}</label>
              </div>
              <div className="photo-tips"><span>Hold the phone level</span><span>Show the floor</span><span>A door helps</span></div>
            </>)}

        {step === 1 && (
          <div className="tile-grid">
            {options?.room_types.map(r => {
              const Icon = ROOM_ICONS[r.code] ?? IconDots
              return <button key={r.code} className={`tile ${roomType === r.code ? 'on' : ''}`} onClick={() => { setRoomType(r.code); setStep(2) }}><Icon /><span>{r.label}</span></button>
            })}
          </div>
        )}

        {step === 2 && (
          <div className="tile-grid three">
            {options?.styles.map(s => {
              return (
                <button key={s.code} className={`style-tile ${style === s.code ? 'on' : ''}`} onClick={() => { setStyle(s.code); setStep(3) }}>
                  <span className="mood art-mood"><StyleArt code={s.code} /></span>
                  {s.label}
                </button>
              )
            })}
            <button className={`style-tile ${style === null ? 'on' : ''}`} onClick={() => { setStyle(null); setStep(3) }}>
              <span className="mood none"><IconNone /></span>No style
            </button>
          </div>
        )}

        {step === 3 && <>
          <p className="sub-title" style={{ marginTop: 0 }}>Budget</p>
          <div className="chip-grid">
            {BUDGETS.map(b => <button key={b} className={`chip ${budget === b ? 'on' : ''}`} onClick={() => setBudget(b)}>{amd(b)}</button>)}
            <button className={`chip ${budget === null ? 'on' : ''}`} onClick={() => setBudget(null)}>No limit</button>
          </div>
          <p className="sub-title">Room size</p>
          <div className="chip-grid">
            {SIZES.map(s => <button key={s.code} className={`chip ${size === s.code ? 'on' : ''}`} onClick={() => setSize(s.code)}>{s.label}</button>)}
            <button className={`chip ${size === null ? 'on' : ''}`} onClick={() => setSize(null)}>Not sure</button>
          </div>
          {error && <p className="error">{error}</p>}
        </>}
      </div>

      <div className="flow-bottom">
        {step === 0 && <button className="primary continue" disabled={!file} onClick={() => setStep(1)}>Continue</button>}
        {step === 0 && !file && <button className="ghost wide" onClick={() => setStep(1)}>Add the photo later</button>}
        {step === 3 && <button className="primary continue" disabled={busy} onClick={create}>{busy ? 'Creating your room…' : 'Create my room'}</button>}
      </div>
    </div>
  )
}
