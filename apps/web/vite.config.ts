import { createReadStream } from "node:fs";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const SUPPORTED_DESKTOP_EDITIONS = new Set([
  "universal",
  "sim",
  "lab",
  "field",
  "autonomy",
]);

export default defineConfig(() => {
  const edition = (process.env.VITE_DRONEDREAM_EDITION ?? "universal")
    .trim()
    .toLowerCase();
  if (!SUPPORTED_DESKTOP_EDITIONS.has(edition)) {
    throw new Error(`Unsupported shared desktop edition: ${edition}`);
  }

  return {
    plugins: [react(), {
      name: "local-campus",
      apply: "serve",
      configureServer(server) {
        const campus = process.env.DRONEDREAM_HAINING;
        if (campus !== "1" && campus !== "courtyard") return;
        const area = campus === "1" ? "grounds" : "courtyard";
        // Explicit local files only. Never put the campus in public/,
        // grant Vite access to the workspace, or expose it to remote clients.
        const root = new URL("../../../Build/PhotoScenes/haining/", import.meta.url);
        const files = new Map([
          ["/observer.glb", `gazebo/${area}/observer.glb`],
          ["/ground.png", `gazebo/${area}/ground.png`],
          ["/registration.json", `gazebo/${area}/registration.json`],
          ["/belfry.ply", "gaussians/belfry/scene.ply"],
          ["/shore.ply", "gaussians/shore/scene.ply"],
          ["/qier.ply", "gaussians/qier/scene.ply"],
        ]);
        server.middlewares.use("/__campus", (req, res) => {
          const fileName = files.get(req.url ?? "");
          const origin = req.headers.origin;
          if (req.method !== "GET" || !fileName || req.socket.remoteAddress !== "127.0.0.1"
            || !/^127\.0\.0\.1(:\d+)?$/.test(req.headers.host ?? "")
            || (origin && origin !== "http://" + req.headers.host)
            || (req.headers["sec-fetch-site"] && req.headers["sec-fetch-site"] !== "same-origin")) {
            res.writeHead(403).end();
            return;
          }
          const path = fileURLToPath(new URL(fileName, root));
          res.setHeader("Content-Type", fileName.endsWith(".json") ? "application/json"
            : fileName.endsWith(".png") ? "image/png"
            : fileName.endsWith(".glb") ? "model/gltf-binary" : "application/octet-stream");
          res.setHeader("Cache-Control", "no-store");
          res.setHeader("Cross-Origin-Resource-Policy", "same-origin");
          const file = createReadStream(path);
          file.on("error", () => {
            if (!res.headersSent) res.writeHead(404).end();
            else res.destroy();
          });
          res.on("close", () => file.destroy());
          file.pipe(res);
        });
      },
    }],
    // Replacing a dedicated compile-time symbol lets Rollup remove lazy route
    // imports owned by another product. Reading import.meta.env through a
    // runtime helper kept every edition page in every shared-core bundle.
    define: {
      __DRONEDREAM_BUILD_EDITION__: JSON.stringify(edition),
    },
    build: {
      // Three.js remains behind the workspace 3D views' lazy boundary. Its
      // dedicated minified vendor chunk is ~500.1 kB (~125 kB gzip), so use a
      // narrow threshold that still catches accidental growth elsewhere.
      chunkSizeWarningLimit: 510,
      rollupOptions: {
        output: {
          manualChunks: {
            three: ["three"],
            "react-vendor": ["react", "react-dom", "react-router-dom"],
            "query-vendor": ["@tanstack/react-query"],
          },
        },
      },
    },
    server: {
      port: 5173,
      host: "127.0.0.1",
      fs: {
        allow: ["../.."],
      },
    },
  };
});
