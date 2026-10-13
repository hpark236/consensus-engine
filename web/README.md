# consensus-engine web UI

Static React + Tailwind + React Bits page rendering `public/data/engine.json`, a snapshot
written by `uv run consensus-engine export-ui` from the repo root. No server, no API calls.

```bash
npm install
npm run dev      # local
npm run build    # static output in dist/
```

React Bits components live as source in `src/components/reactbits/` (from reactbits.dev). Silk has
one local change: its cleanup no longer calls `loseContext()`, which blanked the WebGL canvas
under React StrictMode. CountUp gained a `decimals` prop.
