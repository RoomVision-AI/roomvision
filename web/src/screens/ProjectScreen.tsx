import { useCallback, useEffect, useState } from 'react'
import { api, type Product, type Project } from '../api'
import { IconBack, IconBag, IconCamera, IconGallery, IconPlus } from '../components/icons'
import type { QuickAction } from './Home'
import RoomView from './RoomView'
import ChecklistView from './ChecklistView'

export default function ProjectScreen({ projectId, action, tryOn, onBack }: { projectId: string; action?: QuickAction; tryOn?: { product: Product; all: Product[] }; onBack: () => void }) {
  const [project, setProject] = useState<Project | null>(null)
  const [showList, setShowList] = useState(action === 'list')
  const [photoIdx, setPhotoIdx] = useState(-1)
  const [count, setCount] = useState(0)
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState('')

  const reload = useCallback(() => {
    api.project(projectId).then(p => { setProject(p); setPhotoIdx(i => (i < 0 ? p.photos.length - 1 : i)) }).catch(e => setError(e.message))
    api.checklist(projectId).then(c => setCount(c.items.length)).catch(() => {})
  }, [projectId])
  useEffect(() => { reload() }, [reload])

  async function upload(file: File | undefined) {
    if (!file) return
    setUploading(true); setError('')
    try {
      await api.uploadPhoto(projectId, file)
      const p = await api.project(projectId)
      setProject(p); setPhotoIdx(p.photos.length - 1); setShowList(false)
    } catch (e) { setError((e as Error).message) }
    finally { setUploading(false) }
  }
  const input = (camera: boolean) => <input type="file" accept="image/*" hidden disabled={uploading} {...(camera ? { capture: 'environment' as const } : {})} onChange={e => upload(e.target.files?.[0])} />

  const photo = project?.photos[photoIdx]
  return (
    <main>
      <div className="room-top">
        <button className="circle" onClick={() => (showList ? setShowList(false) : onBack())} aria-label="Back"><IconBack /></button>
        <h1>{showList ? 'Shopping list' : project?.name ?? ''}</h1>
        {showList
          ? <label className="circle button" aria-label="Add a photo" style={{ visibility: 'hidden' }} />
          : <button className="circle bag" onClick={() => setShowList(true)} aria-label={`Shopping list, ${count} items`}><IconBag />{count > 0 && <span className="count">{count}</span>}</button>}
      </div>
      {!project && !error && <p className="mist pad">Loading…</p>}
      {error && <p className="error pad">{error}</p>}

      {project && !showList && (photo
        ? <RoomView key={photo.id} projectId={projectId} roomType={project.room_type} styleCode={project.style_code}
                    budget={project.budget_amd} roomSize={project.room_size_cm} photo={photo} action={action} tryOn={tryOn} onSaved={reload}
                    photoCount={project.photos.length} onNextPhoto={() => setPhotoIdx((photoIdx + 1) % project.photos.length)}
                    addPhoto={<label className="button small" style={{ minHeight: 36, padding: '6px 12px', fontSize: 13.5 }}><IconPlus /> Photo{input(false)}</label>}
                    onPhotoChange={p => setProject({ ...project, photos: project.photos.map(x => x.id === p.id ? p : x) })} />
        : <div style={{ padding: '8px 16px' }}>
            <h2 className="flow-title" style={{ marginTop: 6 }}>Add your room photo</h2>
            <div className="upload-cards">
              <label className="upload-card"><span className="badge"><IconGallery /></span><span className="dashed"><IconPlus /> {uploading ? 'Uploading…' : 'Gallery'}</span>{input(false)}</label>
              <label className="upload-card"><span className="badge"><IconCamera /></span><span className="dashed"><IconPlus /> Camera</span>{input(true)}</label>
            </div>
            <div className="photo-tips"><span>Hold the phone level</span><span>Show the floor</span><span>A door helps</span></div>
          </div>)}

      {project && showList && <ChecklistView projectId={projectId} onChange={reload} />}
      {project && !showList && (
        <button className="delete-room" onClick={async () => {
          if (!window.confirm(`Delete "${project.name}" with its photos and furniture?`)) return
          await api.deleteProject(projectId); onBack()
        }}>Delete this room</button>
      )}
    </main>
  )
}
