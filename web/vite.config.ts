import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// In development the app calls /api/... and Vite forwards it to the FastAPI server on port 8000.
// When deployed, VITE_API_URL points at the real API address instead.
export default defineConfig({
  plugins: [react()],
  server: { host: true, proxy: { '/api': 'http://localhost:8000' } },
  preview: { host: true, proxy: { '/api': 'http://localhost:8000' } },
})
