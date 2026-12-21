// The app's signature: architect-style dimension lines and a tape-measure strip.

/** |←—— 210 cm ——→|  drawn under a product, like on a floor plan. */
export function Dimension({ cm, label }: { cm: number; label?: string }) {
  return (
    <div className="dim" aria-label={`${cm} centimetres ${label ?? 'wide'}`}>
      <span className="dim-line" />
      <span className="dim-text">{cm} cm{label ? ` ${label}` : ''}</span>
      <span className="dim-line" />
    </div>
  )
}

export interface Reading { value: string; unit: string; label: string }

/** A strip of measuring tape: equal columns of readings, optional arrows at both ends. */
export function Tape({ readings, onPrev, onNext }: { readings: Reading[]; onPrev?: () => void; onNext?: () => void }) {
  return (
    <div className={`tape ${onPrev ? 'with-arrows' : ''}`}>
      <div className="tape-ticks" aria-hidden />
      {onPrev && <button className="tape-btn" onClick={onPrev} aria-label="Previous">‹</button>}
      <div className="readings" style={{ gridTemplateColumns: readings.map((_, i) => i === readings.length - 1 ? 'minmax(0, 1.45fr)' : 'minmax(0, 1fr)').join(' ') }}>
        {readings.map(r => (
          <div key={r.label} className="reading">
            <span className="value">{r.value}<small>{r.unit}</small></span>
            <span className="label">{r.label}</span>
          </div>
        ))}
      </div>
      {onNext && <button className="tape-btn" onClick={onNext} aria-label="Next">›</button>}
    </div>
  )
}
