/// <reference types="vite/client" />

/** "engine" for the live site, "demo" for the scripted Wizard-of-Oz site (vite.config.ts). */
declare const __SITE__: "engine" | "demo";

interface ImportMetaEnv {
  readonly VITE_ENGINE_URL?: string;
}
