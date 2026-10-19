# consensus-engine web UI

One codebase, two sites (see the repo README):

```bash
npm install
npm run dev          # engine site; /api proxied to a local `consensus-engine serve` on :8000
npm run dev:demo     # demo site (scripted engine in src/demo, no server needed)
npm run build        # engine site -> dist/, then checks the bundle has no demo content
npm run build:demo   # demo site -> dist-demo/
npm run deploy       # engine site -> consensus-engine-rose.vercel.app
npm run deploy:demo  # demo site   -> consensus-engine-demo.vercel.app (VITE_SITE=demo set on that project)
```

The data source is chosen at build time through the `@source` alias in `vite.config.ts`:
`src/lib/engineSource.ts` (HTTP to the engine server) or `src/demo/source.ts` (scripted). The
engine URL defaults to `VITE_ENGINE_URL`, else the page's own origin; viewers can override it in
the Connect dialog.

React Bits components live as source in `src/components/reactbits/` (from reactbits.dev). Silk has
one local change: its cleanup no longer calls `loseContext()`, which blanked the WebGL canvas
under React StrictMode. CountUp gained a `decimals` prop.

CountUp also no longer snaps back to `from` when `to` changes, so live prices animate smoothly.
