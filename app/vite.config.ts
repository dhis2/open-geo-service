import react from '@vitejs/plugin-react'
import { defaultClientConditions } from 'vite'
import { defineConfig } from 'vitest/config'
import { zarrLayerNan, zarrLayerNanOptimizeDeps } from './zarrLayerNan'

// Built into the Python package, which serves it (system/app.py). A relative base keeps one
// build working under any deployment prefix: the server tells the page where it is mounted.
//
// `npm run dev` serves the app at http://localhost:5173/app/ and forwards everything else to an
// instance on :9000 (`make run`), so the app talks to the API on its own origin, as when built.
const api = process.env.GEOSERVICE_API ?? 'http://127.0.0.1:9000'

export default defineConfig(({ command }) => ({
    base: command === 'build' ? './' : '/app/',
    plugins: [react(), zarrLayerNan()],
    optimizeDeps: zarrLayerNanOptimizeDeps,
    // The open-geo-service package is read from its source here, as npm publishes it built.
    resolve: { conditions: ['ogs-source', ...defaultClientConditions] },
    build: {
        outDir: '../open_geo_service/app',
        emptyOutDir: true,
        // The licences of every package bundled into the app, served beside it.
        license: { fileName: 'licenses.md' },
    },
    test: {
        environment: 'jsdom',
        globals: true,
        setupFiles: ['./src/test/setup.ts'],
    },
    server: {
        proxy: {
            '^/(?!app/|@|src/|node_modules/).*': { target: api, changeOrigin: false },
        },
    },
}))
