import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import { readFileSync, readdirSync } from 'node:fs'
import { createRequire } from 'node:module'
import { dirname, join } from 'node:path'
const require = createRequire(import.meta.url)
const pdfjsRoot = dirname(require.resolve('pdfjs-dist/package.json'))
// Same-origin assets: OCR engine, plus pdf.js CMaps (CID/Asian fonts), standard
// fonts (non-embedded fonts), image decoders (JBIG2/JPEG 2000 scans) and ICC profiles.
const localAssets: Record<string, string> = {
  'ocr/worker.min.js': require.resolve('tesseract.js/dist/worker.min.js'),
  'ocr/eng.traineddata.gz': require.resolve('@tesseract.js-data/eng/4.0.0/eng.traineddata.gz'),
  ...Object.fromEntries(['', '-simd', '-relaxedsimd'].map(variant => {
    const name = `tesseract-core${variant}-lstm.wasm.js`
    return [`ocr/${name}`, require.resolve(`tesseract.js-core/${name}`)]
  })),
  ...Object.fromEntries(['cmaps', 'standard_fonts', 'wasm', 'iccs'].flatMap(folder =>
    readdirSync(join(pdfjsRoot, folder)).filter(name => !name.startsWith('LICENSE') && !name.startsWith('quickjs')).map(name => [`pdfjs/${folder}/${name}`, join(pdfjsRoot, folder, name)]))),
}
const contentType = (name: string) => name.endsWith('.js') || name.endsWith('.mjs') ? 'application/javascript' : name.endsWith('.wasm') ? 'application/wasm' : name.endsWith('.gz') ? 'application/gzip' : 'application/octet-stream'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'VITE_')
  if (mode === 'demo') {
    if (process.env.VERCEL && !env.VITE_DEMO_API_URL) throw new Error('Set VITE_DEMO_API_URL to the deployed demo API origin before deploying.')
    if (env.VITE_DEMO_API_URL) {
      const url = new URL(env.VITE_DEMO_API_URL)
      if (!['https:', 'http:'].includes(url.protocol) || url.pathname !== '/' || url.search || url.hash || url.username || url.password) throw new Error('VITE_DEMO_API_URL must be an http(s) origin without a path or credentials.')
    }
  }
  return ({
  plugins: [react(), {
    name: 'local-document-assets',
    generateBundle() {
      for (const [name, path] of Object.entries(localAssets)) this.emitFile({ type: 'asset', fileName: name, source: readFileSync(path) })
    },
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const name = req.url?.split('?')[0]?.replace(/^\//, '')
        if (!name || !Object.hasOwn(localAssets, name)) return next()
        res.setHeader('Content-Type', contentType(name))
        res.end(readFileSync(localAssets[name]))
      })
    },
  }],
  build: { target: 'es2022', outDir: mode === 'demo' ? 'dist-demo' : 'dist' },
  // changeOrigin off: the API refuses POSTs whose Origin doesn't match Host
  server: { proxy: { '/api': { target: `http://127.0.0.1:${process.env.PORT ?? 8000}`, changeOrigin: false } } },
})
})
