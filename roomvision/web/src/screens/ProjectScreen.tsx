import { useCallback, useEffect, useState } from 'react'
import { amd, api, label, type Options, type Project } from '../api'
import { IconPlus } from '../components/icons'
import RoomView from './RoomView'
import ChecklistView from './ChecklistView'

export default function ProjectScreen({ projectId, options }: { projectId: string; options?: Options }) {
  const [project, setProject] = useState<Project | null>(null)
  const [tab, setTab] = useState<'room' | 'list'>('room')
  const [photoIdx, setPhotoIdx] = useState(0)
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState('')

  const reload = useCallback(() => api.project(projectId).then(setProject).catch(e => setError(e.message)), [projectId])
  useEffect(() => { reload() }, [reload])

  async function upload(file: File | undefined) {
    if (!file) return
    setUploading(true); setError('')
    try {
      await api.uploadPhoto(projectId, file)
      const p = await api.project(projectId)
      setProject(p); setPhotoIdx(p.photos.length - 1); setTab('room')
    } catch (e) { setError((e as Error).message) }
    finally { setUploading(false) }
  }

  if (!project) return <main className="page">{error ? <p className="error">{error}</p> : <p className="mist">Loading</p>}</main>
  const photo = project.photos[photoIdx]
  const roomLabel = label(options?.room_types, project.room_type)
  const facts = [roomLabel !== project.name ? roomLabel : '', label(options?.styles, project.style_code),
                 project.room_size_cm ? `${project.room_size_cm.length / 100} × ${project.room_size_cm.width / 100} m` : '',
                 project.budget_amd ? `Budget ${amd(project.budget_amd)}` : ''].filter(Boolean)
  const addPhoto = (text: string, cls: string) => (
    <label className={`button ${cls}`}>
      {cls.includes('primary') ? null : <IconPlus />}{uploading ? 'Uploading' : text}
      <input type="file" accept="image/*" hidden disabled={uploading} onChange={e => upload(e.target.files?.[0])} />
    </label>
  )

  return (
    <main>
      <div className="project-head">
        <h2 className="page-title">{project.name}</h2>
        <div className="facts">{facts.map(f => <span key={f}>{f}</span>)}</div>
        <div className="tabs" role="tablist">
          <button role="tab" aria-selected={tab === 'room'} className={tab === 'room' ? 'on' : ''} onClick={() => setTab('room')}>Room</button>
          <button role="tab" aria-selected={tab === 'list'} className={tab === 'list' ? 'on' : ''} onClick={() => setTab('list')}>To buy</button>
          <span className="tabs-spacer" />
          {photo && project.photos.length > 1 && project.photos.map((p, i) => (
            <button key={p.id} className={`photo-dot ${i === photoIdx ? 'on' : ''}`} onClick={() => { setPhotoIdx(i); setTab('room') }}
                    aria-label={`Photo ${i + 1}`}>{i + 1}</button>
          ))}
          {photo && addPhoto('Photo', 'ghost small')}
        </div>
      </div>

      {tab === 'room' && (photo
        ? <RoomView key={photo.id} projectId={projectId} roomType={project.room_type} styleCode={project.style_code}
                    budget={project.budget_amd} photo={photo} onSaved={reload}
                    onPhotoChange={p => setProject({ ...project, photos: project.photos.map(x => x.id === p.id ? p : x) })} />
        : <div className="empty">
            <h3 className="serif">Now, a photo of the room</h3>
            <p className="mist">Stand in a corner and hold the phone level at chest height. Get the floor in, and a door if you can: we measure with it.</p>
            {addPhoto('Take or choose a photo', 'primary wide')}
          </div>)}
      {error && <p className="error pad">{error}</p>}

      {tab === 'list' && <ChecklistView projectId={projectId} />}
    </main>
  )
}
