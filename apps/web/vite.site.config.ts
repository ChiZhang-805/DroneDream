import { fileURLToPath } from "node:url";

import { defineConfig, loadEnv, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

const projectRoot = fileURLToPath(new URL(".", import.meta.url));
const serializedRelease = process.env.DRONEDREAM_RELEASE_JSON;
if (serializedRelease) JSON.parse(serializedRelease);

// The classic client chooses the view from the browser URL. Serve one shell
// in development and emit static entry points for hosts without rewrites.
function classicPages(): Plugin {
  const pages = ["cli", "community", "manual", "organization", "pricing", "product"];
  return {
    name: "classic-pages",
    configureServer(server) {
      server.middlewares.use((request, _response, next) => {
        const url = new URL(request.url ?? "/", "http://localhost");
        const route = url.pathname.replace(/\/(index\.html)?$/, "");
        if (pages.some((page) => route === "/classic/" + page)) {
          request.url = "/classic/index.html" + url.search;
        }
        next();
      });
    },
    generateBundle: {
      order: "post",
      handler(_, bundle) {
        const shell = bundle["classic/index.html"];
        if (shell?.type !== "asset") this.error("Missing classic site entry");
        for (const page of pages) {
          this.emitFile({
            type: "asset",
            fileName: "classic/" + page + "/index.html",
            source: shell.source,
          });
        }
      },
    },
  };
}

export default defineConfig(({ mode, isPreview }) => {
  const env = loadEnv(mode, projectRoot, "");
  if (!isPreview) {
    for (const key of ["VITE_SUPABASE_URL", "VITE_SUPABASE_PUBLISHABLE_KEY"]) {
      if (!env[key]?.trim()) {
        throw new Error(`${key} is required for the public website account flow.`);
      }
    }
  }

  return {
    plugins: [react(), classicPages()],
    define: {
      // The public website uses the shared/universal product surface. Defining
      // the edition here keeps shared brand and capability modules safe when
      // they are reached from the browser-only OAuth entry point.
      __DRONEDREAM_BUILD_EDITION__: JSON.stringify("universal"),
      __DRONEDREAM_CONTENT_REVISION__: JSON.stringify(
        process.env.GITHUB_SHA?.trim() || "development",
      ),
      ...(serializedRelease
        ? { __DRONEDREAM_RELEASE__: serializedRelease }
        : {}),
    },
    build: {
      outDir: "site-dist",
      emptyOutDir: true,
      chunkSizeWarningLimit: 520,
      rollupOptions: {
        input: {
          main: `${projectRoot}site.html`,
          product: `${projectRoot}product/index.html`,
          coco: `${projectRoot}coco/index.html`,
          manual: `${projectRoot}manual/index.html`,
          pricing: `${projectRoot}pricing/index.html`,
          community: `${projectRoot}community/index.html`,
          cli: `${projectRoot}cli/index.html`,
          classic: `${projectRoot}classic/index.html`,
          privacy: `${projectRoot}privacy/index.html`,
          terms: `${projectRoot}terms/index.html`,
          organization: `${projectRoot}organization/index.html`,
          oauthConsent: `${projectRoot}oauth/consent/index.html`,
        },
        output: {
          manualChunks: {
            three: ["three"],
            "react-vendor": ["react", "react-dom"],
          },
        },
      },
    },
    server: {
      host: "127.0.0.1",
      port: 4174,
      fs: {
        allow: ["../.."],
      },
    },
    preview: {
      host: "127.0.0.1",
      port: 4174,
    },
  };
});
