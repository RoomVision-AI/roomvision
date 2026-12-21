import { amd } from '../api'

/** One quiet line: what the room costs so far against the budget. Saved pieces in ivory,
 *  the piece being tried in brass, red when over. */
export default function BudgetMeter({ spent, trying, budget }: { spent: number; trying: number; budget: number | null }) {
  const total = spent + trying
  if (!budget) return <div className="meter"><div className="meter-text"><span>Room so far</span><span>{amd(total)}</span></div></div>
  const pct = (n: number) => `${Math.min(100, (n / budget) * 100)}%`
  const over = total > budget
  return (
    <div className={`meter ${over ? 'over' : ''}`}>
      <div className="meter-text">
        <span>{amd(total)} <span className="mist">of {amd(budget)}</span></span>
        <span>{over ? `${amd(total - budget)} over` : `${amd(budget - total)} left`}</span>
      </div>
      <div className="meter-track" role="meter" aria-valuemin={0} aria-valuemax={budget} aria-valuenow={total}>
        <div className="meter-spent" style={{ width: pct(spent) }} />
        <div className="meter-trying" style={{ left: pct(spent), width: pct(trying) }} />
      </div>
    </div>
  )
}
