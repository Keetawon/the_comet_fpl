import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { prefetchPublicPointer } from '@/data/publicData'

// Overlap public data-generation discovery with lazy route bundle loading.
prefetchPublicPointer()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
