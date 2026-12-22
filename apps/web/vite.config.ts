import { createReadStream, existsSync } from "node:fs";
import { spawn, type ChildProcess } from "node:child_process";
import { get } from "node:http";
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

export default defineConfig(({ command }) => {
  const edition = (process.env.VITE_DRONEDREAM_EDITION ?? "universal")
    .trim()
    .toLowerCase();
  if (!SUPPORTED_DESKTOP_EDITIONS.has(edition)) {
    throw new Error(`Unsupported shared desktop edition: ${edition}`);
  }

  return {
    plugins: [react(), {
      name: "local-sculptor",
      apply: "serve",
      configureServer(server) {
        // Explicit developer opt-in. Never run a path, command, prompt or URL
        // from a browser request. Never install packages or fetch weights.
        const python=process.env.DRONEDREAM_SCULPTOR;
        if(!python || !existsSync(python) || !server.httpServer) return;
        const dir=new URL("../../../Models/",import.meta.url);
        const weights=fileURLToPath(new URL("shap-e",dir));
        const vision=fileURLToPath(new URL("clip",dir));
        const libraries=fileURLToPath(new URL("../../../Tools/toolchain/neural",import.meta.url));
        const script=fileURLToPath(new URL("../../tools/maps/neural.py",import.meta.url));
        if(!existsSync(script) || !existsSync(new URL("shap-e/model_index.json",dir))) return;
        let child:ChildProcess|undefined, pending:Promise<boolean>|undefined;
        let closed=false;
        const stop=()=>{closed=true;child?.kill();};
        process.once("exit",stop);
        server.httpServer.once("close",()=>{stop();process.off("exit",stop);});
        const running=()=>new Promise<boolean>(resolve=>{
          const req=get("http://127.0.0.1:17487/ready",{agent:false},res=>{
            res.resume();resolve(res.statusCode===200);
          });
          req.once("error",()=>resolve(false)).setTimeout(800,()=>req.destroy());
        });
        async function ensure() {
          if(await running()) return true;
          if(closed) return false;
          if(!child){
            const args=["-u",script,weights,"--idle","300"];
            const system=Object.fromEntries(Object.entries(process.env).filter(([key])=>
              /^(?:SYSTEMROOT|WINDIR|PATH|PATHEXT|USERPROFILE|LOCALAPPDATA|APPDATA|HOME|TEMP|TMP|PROGRAMDATA|PROGRAMFILES|PROCESSOR_ARCHITECTURE|CUDA_PATH|CUDA_VISIBLE_DEVICES|CUDA_CACHE_PATH|OMP_NUM_THREADS|TORCH_HOME)$/i.test(key)));
            if(existsSync(vision)) args.push("--vision",vision);
            if(process.env.DRONEDREAM_CPU==="1") args.push("--cpu");
            const proc=spawn(python!,args,{windowsHide:true,stdio:["ignore","inherit","inherit"],
              env:{...system,...(existsSync(libraries)?{PYTHONPATH:libraries}:{}),HF_HUB_OFFLINE:"1",TRANSFORMERS_OFFLINE:"1",PYTHONDONTWRITEBYTECODE:"1"}});
            child=proc;
            const ended=()=>{if(child===proc) child=undefined;};
            proc.once("error",ended).once("exit",ended);
          }
          // Cold imports from a relocated toolchain can exceed 90 s on Windows.
          // Share the same warmup across requests and stop if its process exits.
          const starting=child;
          const deadline=performance.now()+180_000;
          while(starting && child===starting && !closed && performance.now()<deadline){
            await new Promise<void>(resolve=>{
              const done=()=>{clearTimeout(timer);starting.off("close",done);resolve();};
              const timer=setTimeout(done,500);
              starting.once("close",done);
            });
            if(closed || child!==starting) return false;
            if(await running()) return true;
          }
          return false;
        }
        server.middlewares.use("/local/sculptor",async(req,res)=>{
          const host=req.headers.host;
          if(req.method!=="POST" || !["127.0.0.1:5173","localhost:5173"].includes(host??"") ||
              req.socket.remoteAddress!=="127.0.0.1" || req.headers.origin!=="http://"+host ||
              req.headers["x-dronedream"]!=="sculpt") {res.writeHead(403).end();return;}
          pending??=ensure().finally(()=>{pending=undefined;});
          res.writeHead(await pending?204:503).end();
        });
      },
    },{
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
      __LOCAL_CAMPUS__: command === "serve" && process.env.DRONEDREAM_HAINING === "1",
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
