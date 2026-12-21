import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource/instrument-serif/400.css'
import '@fontsource/noto-serif-armenian/armenian-400.css'
import '@fontsource-variable/manrope/wght.css'
import '@fontsource/noto-sans-armenian/armenian-400.css'
import '@fontsource/noto-sans-armenian/armenian-600.css'
import './index.css'
import App from './App.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
