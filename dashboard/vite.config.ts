/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const ATOMIC_DASHBOARD_DATA_DIRECTORY =
  /(?:^|[\\/])public[\\/]\.data\.[^\\/]+\.(?:tmp|previous)(?:[\\/]|$)/

/** Keep Vite away from publish generations while Windows atomically swaps them into place. */
export function isAtomicDashboardPublishPath(path: string): boolean {
  return ATOMIC_DASHBOARD_DATA_DIRECTORY.test(path)
}

const FPL_MEDIA_PROXY = {
  '/fpl-media': {
    target: 'https://resources.premierleague.com',
    changeOrigin: true,
    rewrite: (path: string) => path.replace(/^\/fpl-media/, ''),
  },
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': import.meta.dirname + '/src',
    },
  },
  build: {
    rollupOptions: {
      output: {
        // Consolidate shared vendor & tiny utility modules to avoid multi-hop cold TTFB misses.
        manualChunks(id) {
          if (id.includes('node_modules')) {
            if (id.includes('react-dom') || id.includes('/react/') || id.includes('\\react\\')) return 'vendor-react'
            if (id.includes('radix-ui') || id.includes('lucide-react')) return 'vendor-ui'
            if (id.includes('@tanstack')) return 'vendor-table'
            return undefined
          }
          const norm = id.replaceAll('\\', '/')
          if (norm.includes('/src/components/ui/') || norm.includes('/src/data/publicData.ts')) return 'app-shared'
          return undefined
        },
      },
    },
  },
  server: {
    proxy: FPL_MEDIA_PROXY,
    watch: {
      // The publisher creates and immediately renames/removes these siblings of public/data.
      // Watching an in-flight generation can raise EBUSY on Windows. The installed data
      // directory remains watched, so a completed publish still triggers Vite's normal reload.
      ignored: isAtomicDashboardPublishPath,
    },
  },
  preview: {
    proxy: FPL_MEDIA_PROXY,
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
  },
})
