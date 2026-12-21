import { useState } from 'react'
import { amd, api, label, type Options } from '../api'
import { IconBack } from '../components/icons'

const BUDGET_STEPS = [150000, 300000, 500000, 800000, 1200000, 2000000, 3000000, 5000000]

/** Four questions before the first photo: what room, what style, how much, and (optional) how big. */
export default function Setup({ options, onCancel, onCreated }: { options?: Options; onCancel: () => void; onCreated: (id: string) => void }) {
  const [step, setStep] = useState(0)
  const [roomType, setRoomType] = useState<string | null>(null)
  const [style, setStyle] = useState<string | null>(null)
  const [budgetIdx, setBudgetIdx] = useState(3)
  const [noBudget, setNoBudget] = useState(false)
  const [name, setName] = useState('')
  const [size, setSize] = useState({ length: '', width: '', height: '' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const num = (v: string) => (v ? Number(v) : null)
  async function create() {
    setBusy(true); setError('')
    try {
      const r = await api.createProject({
        name: name.trim() || label(options?.room_types, roomType) || 'My room',
        room_type: roomType ?? 'other', style_code: style, budget_amd: noBudget ? null : BUDGET_STEPS[budgetIdx],
        length_cm: num(size.length), width_cm: num(size.width), height_cm: num(size.height),
      })
      onCreated(r.id)
    } catch (e) { setError((e as Error).message); setBusy(false) }
  }

  const titles = ['What room is it?', 'Which style do you like?', 'What is your budget?', 'Name it, and its size if you know it']
  const canNext = [roomType !== null, true, true, true][step]

  return (
    <div className="setup">
      <div className="setup-top">
        <button className="icon-btn" onClick={() => (step === 0 ? onCancel() : setStep(step - 1))} aria-label="Back"><IconBack /></button>
        <div className="steps" aria-label={`Step ${step + 1} of 4`}>
          {titles.map((_, i) => <span key={i} className={i <= step ? 'on' : ''} />)}
        </div>
        <button className="ghost small" onClick={onCancel}>Cancel</button>
      </div>

      <h1 className="setup-title">{titles[step]}</h1>

      {step === 0 && (
        <div className="choice-grid">
          {options?.room_types.map(r => (
            <button key={r.code} className={`choice ${roomType === r.code ? 'on' : ''}`} onClick={() => { setRoomType(r.code); setStep(1) }}>
              {r.label}
            </button>
          ))}
        </div>
      )}

      {step === 1 && (
        <div className="choice-list">
          {options?.styles.map(s => (
            <button key={s.code} className={`choice tall ${style === s.code ? 'on' : ''}`} onClick={() => { setStyle(s.code); setStep(2) }}>
              <span className="choice-name">{s.label}</span>
              <span className="mist small">{s.description}</span>
            </button>
          ))}
          <button className="ghost" onClick={() => { setStyle(null); setStep(2) }}>Not sure yet</button>
        </div>
      )}

      {step === 2 && (
        <div className="budget">
          <div className={`budget-figure ${noBudget ? 'off' : ''}`}>{noBudget ? 'No limit' : amd(BUDGET_STEPS[budgetIdx])}</div>
          <input type="range" min={0} max={BUDGET_STEPS.length - 1} step={1} value={budgetIdx} disabled={noBudget}
                 onChange={e => setBudgetIdx(Number(e.target.value))} aria-label="Budget" />
          <div className="budget-scale mist small"><span>{amd(BUDGET_STEPS[0])}</span><span>{amd(BUDGET_STEPS[BUDGET_STEPS.length - 1])}</span></div>
          <label className="check-row"><input type="checkbox" checked={noBudget} onChange={e => setNoBudget(e.target.checked)} /> I don’t have a budget yet</label>
          <p className="mist small">We keep a running total as you choose furniture, and warn you before you go over.</p>
        </div>
      )}

      {step === 3 && (
        <div className="form-stack">
          <label className="field-label" htmlFor="rname">Name</label>
          <input id="rname" placeholder={label(options?.room_types, roomType)} value={name} onChange={e => setName(e.target.value)} maxLength={100} />
          <p className="field-label">Room size in cm <span className="mist">(optional, helps us say what fits)</span></p>
          <div className="size-row">
            {(['length', 'width', 'height'] as const).map(k => (
              <label key={k} className="size-field">
                <input inputMode="numeric" placeholder={k === 'height' ? '270' : k === 'length' ? '450' : '350'} value={size[k]}
                       onChange={e => setSize({ ...size, [k]: e.target.value.replace(/\D/g, '') })} />
                <span className="mist small">{k}</span>
              </label>
            ))}
          </div>
          {error && <p className="error">{error}</p>}
        </div>
      )}

      <div className="setup-bottom">
        {step < 3
          ? (step > 0 && <button className="primary wide" disabled={!canNext} onClick={() => setStep(step + 1)}>Continue</button>)
          : <button className="primary wide" disabled={busy} onClick={create}>{busy ? 'Creating' : 'Create room'}</button>}
      </div>
    </div>
  )
}
