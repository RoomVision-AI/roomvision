// All calls to the RoomVision API. Every request carries the person's access code.
const BASE: string = import.meta.env.VITE_API_URL ?? ''

let code = ''

export function setCode(c: string) {
  code = c
  try { localStorage.setItem('rv_code', c) } catch { /* private mode: keep it in memory only */ }
}
export function savedCode(): string {
  try { return localStorage.getItem('rv_code') ?? '' } catch { return '' }
}
export function clearCode() {
  code = ''
  try { localStorage.removeItem('rv_code') } catch { /* ignore */ }
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { 'X-Access-Code': code }
  if (init.body && !(init.body instanceof FormData)) headers['Content-Type'] = 'application/json'
  const res = await fetch(BASE + path, { ...init, headers: { ...headers, ...(init.headers as Record<string, string>) } })
  if (!res.ok) {
    let message = res.statusText || 'Something went wrong'
    try {
      const body = await res.json()
      message = typeof body.detail === 'string' ? body.detail : 'Please check what you entered'
    } catch { /* not JSON */ }
    throw new ApiError(res.status, message)
  }
  if (res.status === 204) return undefined as T
  return res.json() as Promise<T>
}

/** Image address for <img src>: images cannot send headers, so the code goes in the address. */
export const media = (url: string) => `${BASE}${url}${url.includes('?') ? '&' : '?'}code=${encodeURIComponent(code)}`

export interface Product {
  id: string; external_id: string; name: string; brand: string | null; store: string
  product_url: string; availability: string; styles: string[]; category: string
  size_cm: { width: number; depth: number; height: number } | null
  size_is_estimate: boolean; cutout_url: string | null; placeable: boolean; photo_yaw_deg: number
  price_amd: number | null; regular_price_amd: number | null; promo_until: string | null
  price_checked_at: string | null; price_is_stale: boolean
}
export interface Calibration {
  horizon_y: number; camera_height_m: number; focal_px: number; focal_source: string
  method: string; reference_object: Record<string, unknown> | null; confidence: number
}
export interface Photo { id: string; width_px: number; height_px: number; image_url: string; scene_url: string; paint_layers: number; calibration: Calibration; notes?: string[] }
export interface ProjectSummary { id: string; name: string; budget_amd: number | null; style_code: string | null; room_type: string | null; photos: number; cover_url: string | null }
export interface Project { id: string; name: string; budget_amd: number | null; style_code: string | null; room_type: string | null
  room_size_cm: { length: number; width: number; height: number | null } | null; photos: Photo[]; renders: { id: string; photo_id: string; image_url: string }[] }
export interface RenderInfo { distance_m: number; width_px: number; height_px: number; confidence?: number; method?: string }
export interface ChecklistItem {
  id: string; product_id: string; name: string; store: string; product_url: string; availability: string
  quantity: number; price_when_added_amd: number; price_now_amd: number | null; price_checked_at: string | null
  price_is_stale: boolean; price_changed: boolean; is_purchased: boolean
}
export interface Checklist { items: ChecklistItem[]; total_amd: number; still_to_buy_amd: number; budget_amd: number | null; over_budget_amd: number | null }
export interface SimilarProduct extends Product { alike_percent: number }
export interface ProductFilters { q?: string; max_price?: number; max_width_cm?: number; category?: string }
export interface Choice { code: string; label: string; description?: string }
export interface Options { room_types: Choice[]; styles: Choice[] }
export interface Category { slug: string; name: string; products: number; suits_room: boolean }
export interface NewRoom {
  name: string; room_type: string; style_code: string | null; budget_amd: number | null
  length_cm: number | null; width_cm: number | null; height_cm: number | null
}

export interface PlacedPiece { item_id: string; x: number; y: number; flip: boolean; product: Product }

export interface FurnishResult {
  pieces: { product_id: string; name: string; category: string; price_amd: number; width_cm: number; x: number; y: number }[]
  set_amd: number; total_amd: number; budget_amd: number | null; round: number
}

/** "Will it fit?" in one line, from the room size given in setup (null when the size is unknown). */
export function fitLine(widthCm: number, room: { length: number; width: number } | null): { ok: boolean; text: string } | null {
  if (!room) return null
  const wall = Math.max(room.length, room.width)
  const left = (wall - widthCm) / 100
  if (left < 0.3) return { ok: false, text: `too wide for your ${(wall / 100).toFixed(1)} m wall` }
  return { ok: true, text: `fits, ${left.toFixed(1)} m left on the ${(wall / 100).toFixed(1)} m wall` }
}

export const api = {
  me: () => request<{ name: string }>('/api/me'),
  products: (f: ProductFilters = {}) => {
    const p = new URLSearchParams()
    if (f.q) p.set('q', f.q)
    if (f.max_price) p.set('max_price', String(f.max_price))
    if (f.max_width_cm) p.set('max_width_cm', String(f.max_width_cm))
    if (f.category) p.set('category', f.category)
    return request<Product[]>(`/api/products?${p}`)
  },
  projects: () => request<ProjectSummary[]>('/api/projects'),
  project: (id: string) => request<Project>(`/api/projects/${id}`),
  options: () => request<Options>('/api/options'),
  categories: (roomType?: string | null) => request<Category[]>(`/api/categories${roomType ? `?room_type=${roomType}` : ''}`),
  createProject: (room: NewRoom) => request<{ id: string }>('/api/projects', { method: 'POST', body: JSON.stringify(room) }),
  deleteProject: (id: string) => request<void>(`/api/projects/${id}`, { method: 'DELETE' }),
  similar: (file: File, box: { x0: number; y0: number; x1: number; y1: number }, category: string | null) => {
    const form = new FormData()
    form.append('file', file)
    for (const [k, v] of Object.entries(box)) form.append(k, v.toFixed(4))
    if (category) form.append('category', category)
    return request<{ method: 'ai' | 'colour'; results: SimilarProduct[] }>('/api/similar', { method: 'POST', body: form })
  },
  uploadPhoto: (projectId: string, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<Photo>(`/api/projects/${projectId}/photos`, { method: 'POST', body: form })
  },
  calibrate: (photoId: string, top: number, bottom: number, heightCm: number) =>
    request<Photo>(`/api/photos/${photoId}/calibration`, {
      method: 'PUT',
      body: JSON.stringify({ door_top_y: top, door_bottom_y: bottom, door_height_cm: heightCm, door_confirmed: true }),
    }),
  preview: async (photoId: string, productId: string, x: number, y: number, flip: boolean, excludeItem?: string) => {
    const res = await fetch(`${BASE}/api/photos/${photoId}/preview`, {
      method: 'POST',
      headers: { 'X-Access-Code': code, 'Content-Type': 'application/json' },
      body: JSON.stringify({ product_id: productId, x, y, flip, exclude_item: excludeItem ?? null }),
    })
    if (!res.ok) {
      let message = 'Could not place it there'
      try { const b = await res.json(); if (typeof b.detail === 'string') message = b.detail } catch { /* ignore */ }
      throw new ApiError(res.status, message)
    }
    const info = JSON.parse(res.headers.get('X-Render-Info') ?? '{}') as RenderInfo
    return { url: URL.createObjectURL(await res.blob()), info }
  },
  furnish: (photoId: string, round: number, avoid: string[] = []) =>
    request<FurnishResult>(`/api/photos/${photoId}/furnish`, { method: 'POST', body: JSON.stringify({ round, avoid }) }),
  saveRender: (photoId: string, productId: string, x: number, y: number, flip: boolean) =>
    request<{ render_id: string; image_url: string }>(`/api/photos/${photoId}/renders`, {
      method: 'POST', body: JSON.stringify({ product_id: productId, x, y, flip }),
    }),
  paint: (photoId: string, x: number, y: number, color: string, colorName: string) =>
    request<{ paint_layers: number; area_share: number }>(`/api/photos/${photoId}/paint`, {
      method: 'POST', body: JSON.stringify({ x, y, color, color_name: colorName }),
    }),
  undoPaint: (photoId: string) => request<{ paint_layers: number }>(`/api/photos/${photoId}/paint/last`, { method: 'DELETE' }),
  clearPaint: (photoId: string) => request<{ paint_layers: number }>(`/api/photos/${photoId}/paint`, { method: 'DELETE' }),
  checklist: (projectId: string) => request<Checklist>(`/api/projects/${projectId}/checklist`),
  setPurchased: (itemId: string, is_purchased: boolean) =>
    request(`/api/plan-items/${itemId}`, { method: 'PATCH', body: JSON.stringify({ is_purchased }) }),
  pieces: (photoId: string) => request<PlacedPiece[]>(`/api/photos/${photoId}/pieces`),
  movePiece: (itemId: string, productId: string, x: number, y: number, flip: boolean) =>
    request<unknown>(`/api/plan-items/${itemId}/placement`, { method: 'PUT', body: JSON.stringify({ product_id: productId, x, y, flip }) }),
  removeItem: (itemId: string) => request<void>(`/api/plan-items/${itemId}`, { method: 'DELETE' }),
}

export const amd = (n: number | null | undefined) => (n == null ? '–' : `${n.toLocaleString('en-US')} ֏`)
/** Store names start with the product type in Armenian ("Բազմոց" = sofa); the app shows it separately. */
export const shortName = (name: string) => {
  // "Բազմոց HOBEL ANGEL 2 F/P BROWN BELLA 6/ BENORRY 1012 (1)" -> "Hobel Angel 2 F/P"
  const latin = name.replace(/^\S+\s+(?=[A-Z])/, '').split(/\s\/|\/\s|\(/)[0].trim()
  const words = latin.split(/\s+/).slice(0, 4).map(w => (/^[A-Z]{2,}$/.test(w) ? w[0] + w.slice(1).toLowerCase() : w))
  return words.join(' ') || name
}
export const label = (choices: Choice[] | undefined, code: string | null | undefined) => choices?.find(c => c.code === code)?.label ?? ''

/** True-scale size of a product standing with its front edge at photo row y (same maths as
 *  render/placement.py target_box), so the app can show it live while you drag. */
export function trueScaleBox(cal: Calibration, p: Product, y: number) {
  if (!p.size_cm || y <= cal.horizon_y + 2) return null
  const yaw = (p.photo_yaw_deg * Math.PI) / 180
  const W = p.size_cm.width / 100, D = p.size_cm.depth / 100, H = p.size_cm.height / 100
  const across = W * Math.cos(yaw) + D * Math.sin(yaw)
  const into = W * Math.sin(yaw) + D * Math.cos(yaw)
  const f = cal.focal_px, hc = cal.camera_height_m, yh = cal.horizon_y
  const zFront = (f * hc) / (y - yh)
  const zBack = zFront + into
  const width = (f * across) / (zFront + into / 2)
  const top = yh + (f * (hc - H)) / zBack
  return { width, height: y - top, distance: zFront }
}
