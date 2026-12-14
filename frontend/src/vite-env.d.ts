/// <reference types="vite/client" />

declare module "*.module.css" {
  const classes: Record<string, string>;
  export default classes;
}

/** The release version from package.json (vite.config.ts). */
declare const __APP_VERSION__: string;
