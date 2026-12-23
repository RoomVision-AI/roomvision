// Small drawn rooms, one per style, so the choice is visual without stock photos.
// Each shows the style's typical wall, floor, sofa shape and one or two signature details.
export default function StyleArt({ code }: { code: string }) {
  const common = { viewBox: '0 0 120 120', width: '100%', height: '100%', 'aria-hidden': true, preserveAspectRatio: 'xMidYMid slice' as const }
  if (code === 'modern') return (
    <svg {...common}>
      <rect width="120" height="80" fill="#e4e6e8" /><rect y="80" width="120" height="40" fill="#8e949a" />
      <rect x="22" y="20" width="30" height="22" fill="#2f3a4c" /><rect x="56" y="20" width="16" height="22" fill="#c9a467" />
      <path d="M92 86 V36 q0-10 -12-10" stroke="#1c1a17" strokeWidth="2.2" fill="none" /><path d="M74 26 h12 l-6 8z" fill="#1c1a17" />
      <rect x="14" y="62" width="70" height="16" rx="2" fill="#2f3a4c" /><rect x="14" y="54" width="70" height="10" rx="2" fill="#3b4759" />
      <rect x="18" y="78" width="3" height="5" fill="#1c1a17" /><rect x="77" y="78" width="3" height="5" fill="#1c1a17" />
      <rect x="30" y="92" width="40" height="5" fill="#1c1a17" /><rect x="33" y="97" width="3" height="8" fill="#1c1a17" /><rect x="64" y="97" width="3" height="8" fill="#1c1a17" />
    </svg>)
  if (code === 'minimalist') return (
    <svg {...common}>
      <rect width="120" height="82" fill="#f7f5f1" /><rect y="82" width="120" height="38" fill="#e3ddd3" />
      <rect x="20" y="66" width="80" height="12" rx="3" fill="#ffffff" stroke="#d6d0c6" /><rect x="20" y="58" width="80" height="9" rx="3" fill="#f2efe9" stroke="#d6d0c6" />
      <rect x="24" y="78" width="2" height="4" fill="#bdb6ab" /><rect x="94" y="78" width="2" height="4" fill="#bdb6ab" />
      <circle cx="96" cy="36" r="9" fill="none" stroke="#cfc8bd" strokeWidth="1.5" />
    </svg>)
  if (code === 'scandinavian') return (
    <svg {...common}>
      <rect width="120" height="78" fill="#f2ede4" /><rect y="78" width="120" height="42" fill="#dcc29a" />
      {[0, 14, 28, 42, 56, 70, 84, 98, 112].map(x => <line key={x} x1={x} y1="78" x2={x - 8} y2="120" stroke="#cfb184" strokeWidth="1" />)}
      <ellipse cx="55" cy="100" rx="40" ry="9" fill="#efe9de" />
      <rect x="22" y="22" width="18" height="24" fill="#fff" stroke="#c9b28c" /><path d="M25 42 l5-8 4 5 3-3 3 6z" fill="#a9b796" />
      <rect x="18" y="64" width="64" height="13" rx="3" fill="#9aa889" /><rect x="18" y="55" width="64" height="11" rx="3" fill="#aab898" />
      <line x1="24" y1="77" x2="21" y2="86" stroke="#b08d57" strokeWidth="2" /><line x1="76" y1="77" x2="79" y2="86" stroke="#b08d57" strokeWidth="2" />
      <rect x="94" y="66" width="10" height="14" rx="2" fill="#efe4d2" /><path d="M99 66 q-12-14 -6-26 q4 10 6 0 q4 12 8 4 q2 12 -8 22z" fill="#6f8f5e" />
    </svg>)
  if (code === 'classic') return (
    <svg {...common}>
      <rect width="120" height="80" fill="#efe2cc" /><rect y="80" width="120" height="40" fill="#8a5a3c" />
      <rect y="64" width="120" height="16" fill="#e4d3b6" /><line x1="0" y1="64" x2="120" y2="64" stroke="#cdb88f" />
      <rect x="40" y="16" width="34" height="26" fill="#6d4a2c" /><rect x="43" y="19" width="28" height="20" fill="#b08d57" />
      <line x1="60" y1="0" x2="60" y2="8" stroke="#8a6a33" /><path d="M50 8 h20 l-4 6 h-12z" fill="#c9a467" />
      <rect x="16" y="66" width="76" height="14" rx="3" fill="#6b2a35" /><rect x="22" y="54" width="64" height="14" rx="6" fill="#7a3340" />
      <circle cx="18" cy="66" r="7" fill="#7a3340" /><circle cx="90" cy="66" r="7" fill="#7a3340" />
      <path d="M22 80 l-2 7M86 80 l2 7" stroke="#3f2416" strokeWidth="2.5" />
      <ellipse cx="54" cy="102" rx="42" ry="9" fill="#a5443f" opacity=".55" />
    </svg>)
  return null
}
