// Small line icons, drawn for this app (1.6 px strokes, round caps).
const base = { width: 22, height: 22, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.6, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const, 'aria-hidden': true }

export const IconSofa = () => <svg {...base}><path d="M5 11V8a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v3" /><path d="M3 13a2 2 0 1 1 4 0v2h10v-2a2 2 0 1 1 4 0v4H3z" /><path d="M5 17v2M19 17v2" /></svg>
export const IconBrush = () => <svg {...base}><path d="M14 4l6 6-7 7-6-6z" /><path d="M7 11l-3 3c-1 1-1 3 0 4s3 1 4 0l3-3" /></svg>
export const IconRuler = () => <svg {...base}><rect x="3" y="8" width="18" height="8" rx="1.5" /><path d="M7 8v3M11 8v4M15 8v3M19 8v2" /></svg>
export const IconEye = () => <svg {...base}><path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12z" /><circle cx="12" cy="12" r="2.5" /></svg>
export const IconFlip = () => <svg {...base}><path d="M12 3v18" strokeDasharray="2 2" /><path d="M9 7 4 12l5 5zM15 7l5 5-5 5z" /></svg>
export const IconPlus = () => <svg {...base}><path d="M12 5v14M5 12h14" /></svg>
export const IconBack = () => <svg {...base}><path d="M15 5l-7 7 7 7" /></svg>
export const IconNext = () => <svg {...base}><path d="M9 5l7 7-7 7" /></svg>
export const IconUndo = () => <svg {...base}><path d="M9 7 4 12l5 5" /><path d="M4 12h10a6 6 0 0 1 0 12" /></svg>
export const IconTrash = () => <svg {...base}><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3" /></svg>
