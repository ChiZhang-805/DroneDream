/** Render actual Gaussian PLY through a native Windows WebGL2 camera.
 * No user browser or application is opened. This isolated renderer is a build
 * qualification tool, not yet the installed flight camera or flight evidence.
 */
import { chromium } from '../../apps/web/node_modules/playwright/index.mjs';
import { createServer } from 'node:http';
import { createReadStream } from 'node:fs';
import { mkdir, readFile, stat, writeFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { resolve, dirname, join, basename, relative, isAbsolute } from 'node:path';
import { parseArgs } from 'node:util';

const { values } = parseArgs({ options: {
    scene: { type: 'string' }, engine: { type: 'string' }, output: { type: 'string' },
    camera: { type: 'string', default: '-40,-84,35.821' },
    target: { type: 'string', default: '0,0,35.821' },
    width: { type: 'string', default: '1280' }, height: { type: 'string', default: '720' },
    seconds: { type: 'string', default: '30' },
    hfov: { type: 'string', default: '1.3' },
    budget: { type: 'string' },
    far: { type: 'string', default: '3000' },
    view: { type: 'string' },
    'frame-sink': { type: 'string' },
} });
const scenePath = resolve(values.scene), enginePath = resolve(values.engine);
const output = resolve(values.output);
const frameSink = values['frame-sink'] ? new URL(values['frame-sink']) : null;
if (frameSink && (frameSink.protocol !== 'http:' || frameSink.hostname !== '127.0.0.1'))
    throw new Error('The development camera receiver must be on local loopback');
const metadata = JSON.parse(await readFile(join(dirname(scenePath), 'scene.json'), 'utf8'));
const config = {
    camera: values.camera.split(',').map(Number), target: values.target.split(',').map(Number),
    width: Number(values.width), height: Number(values.height), seconds: Number(values.seconds),
    horizontalFovRadians: Number(values.hfov), budget: Number(values.budget ?? metadata.gaussians ?? 2000000),
    farClip: Number(values.far),
    calibrated: values.view === undefined ? null : metadata.views?.find(v => v.name === values.view),
};
if (values.view !== undefined && (!config.calibrated || metadata.coordinate_frame !== 'colmap-normalized'))
    throw new Error('The requested calibrated view is not present in this photo scene');
if (config.calibrated) {
    const {K, size} = config.calibrated;
    config.horizontalFovRadians = Math.atan(K[0][2]/K[0][0]) + Math.atan((size[0]-K[0][2])/K[0][0]);
}
const partitioned = basename(scenePath) === 'scene.json' && metadata.partitioned;
const mesh = scenePath.endsWith('.glb') || partitioned;
const streaming = basename(scenePath) === 'lod-meta.json';
const assetUrl = '/scene/' + basename(scenePath);
const hash = async path => {
    const hasher = createHash('sha256');
    for await (const chunk of createReadStream(path)) hasher.update(chunk);
    return hasher.digest('hex');
};
const plyHash = await hash(scenePath);
if (!mesh && !streaming && metadata.sha256 !== plyHash) throw new Error('Gaussian input differs from its scene manifest');
const allowed = new Map([['/engine.js', [enginePath, 'text/javascript']], [assetUrl, [scenePath, 'application/octet-stream']]]);
if (partitioned) {
    for (const part of metadata.partitions) {
        const path = resolve(dirname(scenePath), part.uri);
        const local = relative(dirname(scenePath), path);
        if (local.startsWith('..') || isAbsolute(local) || await hash(path) !== part.sha256)
            throw new Error('Observed mesh partition differs from its manifest: ' + part.uri);
        allowed.set('/scene/' + part.uri, [path, 'application/octet-stream']);
    }
}
if (streaming || partitioned) {
    for (const [name, expected] of Object.entries(metadata.files ?? {})) {
        const path = resolve(dirname(scenePath), name);
        const local = relative(dirname(scenePath), path);
        if (local.startsWith('..') || isAbsolute(local) || await hash(path) !== expected.sha256)
            throw new Error('Streamed Gaussian asset differs from its manifest: ' + name);
        allowed.set('/scene/' + name, [path, name.endsWith('.json') ? 'application/json'
            : name.endsWith('.png') ? 'image/png' : 'application/octet-stream']);
    }
}
await mkdir(output, { recursive: true });
const html = `<!doctype html><meta charset="utf-8"><style>body{margin:0}canvas{display:block}</style>
<canvas id="camera" width="${config.width}" height="${config.height}"></canvas>
<script src="/engine.js"></script><script>
window.ready = (async () => {
 console.log('Creating WebGL camera');
 const canvas = document.getElementById('camera');
 const config = ${JSON.stringify(config)};
 const app = new pc.Application(canvas, { graphicsDeviceOptions: {
   antialias: false, alpha: false, preserveDrawingBuffer: true, powerPreference: 'high-performance'
 }});
 app.graphicsDevice.maxPixelRatio = 1;
 app.resizeCanvas(config.width, config.height);
 const camera = new pc.Entity('Calibrated image camera');
 const verticalFov = config.calibrated
   ? (Math.atan(config.calibrated.K[1][2]/config.calibrated.K[1][1]) +
      Math.atan((config.calibrated.size[1]-config.calibrated.K[1][2])/config.calibrated.K[1][1]))*180/Math.PI
   : 2*Math.atan(Math.tan(config.horizontalFovRadians/2)*config.height/config.width)*180/Math.PI;
 camera.addComponent('camera', { clearColor: config.calibrated ? new pc.Color(0,0,0) : new pc.Color(.65,.78,.9),
   nearClip: config.calibrated ? .001 : .1, farClip: config.farClip, fov: verticalFov });
 app.root.addChild(camera);
 const enu = a => new pc.Vec3(a[0], a[2], -a[1]);
 let photoTransform;
 if (config.calibrated) {
   const {K, w2c, size} = config.calibrated;
   // COLMAP: right/down/forward. PlayCanvas camera: right/up/backward.
   // Keep the scene in its source world; convert only camera basis columns.
   photoTransform = new pc.Mat4().set(w2c[0].map((_,c) => w2c.map(row => row[c])).flat()).invert();
   for (let i=4;i<12;i++) photoTransform.data[i] *= -1;
   camera.setPosition(photoTransform.getTranslation());
   camera.setRotation(new pc.Quat().setFromMat4(photoTransform));
   const fx=K[0][0]*config.width/size[0], fy=K[1][1]*config.height/size[1];
   const cx=K[0][2]*config.width/size[0], cy=K[1][2]*config.height/size[1];
   const n=camera.camera.nearClip, f=camera.camera.farClip;
   camera.camera.calculateProjection = matrix => matrix.set([
     2*fx/config.width,0,0,0, 0,2*fy/config.height,0,0,
     1-2*cx/config.width,2*cy/config.height-1,-(f+n)/(f-n),-1,
     0,0,-2*f*n/(f-n),0]);
 } else {
   camera.setPosition(enu(config.camera));
   camera.lookAt(enu(config.target));
 }
 app.start();
 app.scene.gsplat.splatBudget = config.budget;
 app.scene.gsplat.splatBudgetMode = pc.GSPLAT_BUDGET_LIMIT;
 console.log('Loading observed city');
 const city = new pc.Entity('Observed city');
 app.root.addChild(city);
 let asset, loadedPartitions = 0;
 const load = async (url, type) => {
   const item = new pc.Asset('Observed city resource', type, { url });
   app.assets.add(item);
   await new Promise((done, fail) => { item.ready(done); item.on('error', fail); app.assets.load(item); });
   return item;
 };
 if (${partitioned}) {
   // Qualification renders retain every source pixel. Only whole partitions
   // outside the measured camera corridor are omitted, never decimated.
   await new Promise(done => app.once('frameend', done));
   const visible = ${JSON.stringify(partitioned ? metadata.partitions : [])}.filter(part => {
     const [lo, hi] = part.bounds_enu_m ?? part.bounds_local;
     const centre = enu(lo.map((v,i) => (v+hi[i])/2));
     const radius = Math.hypot(...lo.map((v,i) => (hi[i]-v)/2)) + 5;
     return camera.camera.frustum.containsSphere(new pc.BoundingSphere(centre, radius));
   });
   let next = 0;
   await Promise.all(Array.from({length: 4}, async () => {
     while (next < visible.length) {
       const part = visible[next++];
       const item = await load('/scene/' + part.uri, 'container');
       city.addChild(item.resource.instantiateRenderEntity()); loadedPartitions++;
     }
   }));
 } else {
   asset = await load('${assetUrl}', '${mesh ? 'container' : 'gsplat'}');
   if (${mesh}) city.addChild(asset.resource.instantiateRenderEntity());
 }
 console.log('Observed city loaded');
 if (!${mesh}) {
   if (!config.calibrated) city.setEulerAngles(-90, 0, 0); // ENU PLY only; photo PLY keeps COLMAP world.
   city.addComponent('gsplat', { asset });
   city.gsplat.lodBaseDistance = 25;
   city.gsplat.lodMultiplier = 2;
 }
 if (${mesh}) {
   // Preserve slanted facade detail instead of relying on isotropic minification.
   for (const render of city.findComponents('render')) for (const instance of render.meshInstances) {
     for (const name of ['diffuseMap', 'emissiveMap']) {
       const texture = instance.material[name];
       if (texture) texture.anisotropy = app.graphicsDevice.maxAnisotropy;
     }
   }
 }
 const streamState = () => {
   const cameraData = app.renderer.gsplatDirector?.camerasMap.get(camera.camera.camera);
   const managers = [...(cameraData?.layersMap.values() ?? [])].map(l => l.gsplatManager).filter(Boolean);
   return { active_splats: managers.reduce((n,m) => n+(m.world.currentState?.totalActiveSplats ?? 0),0),
     pending_loads: managers.reduce((n,m) => n+m.world.pendingLoadCount,0),
     updating: managers.some(m => m.world.awaitingLodUpdate || m.hasPendingSort) };
 };
 const settle = async () => {
   const started = performance.now(); let stable = started;
   while (performance.now()-started < 60000) {
     await new Promise(done => setTimeout(done, 100));
     const state = streamState();
     if (!${mesh} && (state.active_splats === 0 || state.pending_loads || state.updating)) stable = performance.now();
     if (performance.now()-stable > 1500) return state;
   }
   throw new Error('Scene did not finish loading its requested detail');
 };
 const initialStream = await settle();
 const gl = app.graphicsDevice.gl;
 const extension = gl.getExtension('WEBGL_debug_renderer_info');
 const identity = { version: pc.version, width: canvas.width, height: canvas.height,
   renderer: extension ? gl.getParameter(extension.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
   vendor: extension ? gl.getParameter(extension.UNMASKED_VENDOR_WEBGL) : gl.getParameter(gl.VENDOR),
   vertices: asset?.resource.gsplatData?.numSplats ?? null,
   loaded_partitions: loadedPartitions,
   horizontal_fov_degrees: config.horizontalFovRadians*180/Math.PI,
   vertical_fov_degrees: verticalFov, initial_stream: initialStream };
 window.capture = () => canvas.toDataURL('image/png');
 window.forwardFrame = async sequence => {
   await new Promise(done => app.once('frameend', done));
   const capturedAt = Date.now();
   const pose = [...camera.getWorldTransform().data];
   // Export the actual current pose in the camera's right/down/forward basis.
   for (let i=4;i<12;i++) pose[i] *= -1;
   const rgba = new Uint8Array(canvas.width*canvas.height*4);
   const readbackStarted = performance.now();
   gl.readPixels(0, 0, canvas.width, canvas.height, gl.RGBA, gl.UNSIGNED_BYTE, rgba);
   const gpuReadbackMs = performance.now()-readbackStarted;
   const metadata = {
     captured_at_unix_ms: capturedAt, width: canvas.width, height: canvas.height,
     world_from_camera_cv: [0,1,2,3].map(r => [0,1,2,3].map(c => pose[c*4+r])),
     sequence, source_asset_sha256: '${plyHash}',
     gpu_readback_ms: gpuReadbackMs,
     pixel_format: 'rgba8-bottom-up', timestamp_basis: 'standalone-render-frame-not-gazebo',
     flight_qualified: false };
   // Only the first frame carries a PNG parity reference. All regular frames
   // travel as binary pixels over local HTTP, without CDP/base64 serialization.
   if (sequence === 1) window.rawParityPng = canvas.toDataURL('image/png');
   const hashStarted = performance.now();
   metadata.raw_sha256 = [...new Uint8Array(await crypto.subtle.digest('SHA-256', rgba))]
     .map(v => v.toString(16).padStart(2,'0')).join('');
   metadata.browser_hash_ms = performance.now()-hashStarted;
   const response = await fetch(${JSON.stringify(frameSink?.href ?? '/frame')}, { method: 'POST', headers: {
     'Content-Type': 'application/octet-stream', 'X-Camera-Frame': JSON.stringify(metadata)
   }, body: rgba });
   if (!response.ok) throw new Error('Camera receiver rejected frame: '+response.status);
   return response.json();
 };
 window.setCamera = async (position, target) => {
   camera.setPosition(enu(position)); camera.lookAt(enu(target));
   await settle();
 };
 window.measure = async () => {
   const frameTimes = [], readbackTimes = [];
   const started = performance.now(); let previous = started;
   console.log('Measuring moving camera');
   await new Promise(done => {
     const finish = () => { app.off('update', move); app.off('frameend', frame); done(); };
     const deadline = setTimeout(finish, config.seconds*1000+2000);
     // Move before rendering so exported pose and pixels refer to the same frame.
     function move() {
       const elapsed=(performance.now()-started)/1000;
       if (photoTransform) {
         const d=photoTransform.data, shift=Math.sin(elapsed*.3)*.01;
         camera.setPosition(d[12]+d[0]*shift, d[13]+d[1]*shift, d[14]+d[2]*shift);
       } else {
         camera.setPosition(enu([config.camera[0]+Math.sin(elapsed*.3)*2, config.camera[1], config.camera[2]]));
         camera.lookAt(enu(config.target));
       }
     }
     function frame() {
       const now = performance.now(); frameTimes.push(now-previous); previous=now;
       if ((now-started)/1000 >= config.seconds) { clearTimeout(deadline); finish(); }
     }
     app.on('update', move);
     app.on('frameend', frame);
   });
   // Measure export separately; renderer frame rate is not sensor delivery rate.
   for(let i=0;i<10;i++) { const before=performance.now(); canvas.toDataURL('image/png'); readbackTimes.push(performance.now()-before); }
   return { frames: frameTimes.length, elapsed_seconds: (previous-started)/1000,
     context_lost: gl.isContextLost(), final_stream: streamState(),
     frame_ms: frameTimes, png_export_ms: readbackTimes };
 };
 return identity;
})();
</script>`;

let requestedBytes = 0, requestedFiles = new Set();
const server = createServer(async (request, response) => {
    if (request.url === '/') { response.setHeader('Content-Type', 'text/html'); response.end(html); return; }
    const entry = allowed.get(request.url);
    if (!entry) { response.writeHead(404); response.end(); return; }
    const [path, mime] = entry;
    requestedFiles.add(request.url);
    response.setHeader('Content-Type', mime);
    const size = (await stat(path)).size;
    requestedBytes += size;
    response.setHeader('Content-Length', size);
    createReadStream(path).pipe(response);
});
await new Promise(done => server.listen(0, '127.0.0.1', done));
let browser;
const errors = [];
try {
    browser = await chromium.launch({ headless: true, args: ['--use-angle=d3d11', '--force_high_performance_gpu'] });
    const page = await browser.newPage({ viewport: { width: config.width, height: config.height } });
    page.on('pageerror', error => { errors.push(String(error)); console.error(String(error)); });
    page.on('console', message => { console.log(message.text()); if (message.type() === 'error') errors.push(message.text()); });
    const began = performance.now();
    await page.goto(`http://127.0.0.1:${server.address().port}`, { timeout: 120000 });
    const renderer = await page.evaluate(() => Promise.race([window.ready,
        new Promise((_, fail) => setTimeout(() => fail(new Error('Gaussian camera startup timed out')), 90000))]));
    console.log(JSON.stringify({ phase: 'camera-ready', renderer }));
    const loadSeconds = (performance.now()-began)/1000;
    const saveFrame = async name => {
        const data = await page.evaluate(() => window.capture());
        const bytes = Buffer.from(data.split(',')[1], 'base64');
        await writeFile(join(output, name), bytes);
        return createHash('sha256').update(bytes).digest('hex');
    };
    const firstHash = await saveFrame('camera.png');
    // The receiver is an optional developer harness; it does not claim Gazebo
    // timestamps, metric scale, hardware exposure, or installed flight control.
    // Keep the loop in the renderer: a CDP round trip for each camera frame
    // otherwise throttles delivery independently of actual rendering speed.
    const { measurement, forwarded } = await page.evaluate(async enabled => {
        const forwarded = [];
        let measuring = true;
        const relay = async () => {
            while (measuring && enabled) {
                const began = performance.now();
                forwarded.push(await window.forwardFrame(forwarded.length+1));
                await new Promise(done => setTimeout(done, Math.max(0, 100-(performance.now()-began))));
            }
        };
        const [measurement] = await Promise.all([
            window.measure().finally(() => { measuring = false; }), relay()
        ]);
        return { measurement, forwarded };
    }, Boolean(frameSink));
    if (frameSink) {
        const reference = await page.evaluate(() => window.rawParityPng);
        await writeFile(join(output, 'raw-parity-reference.png'), Buffer.from(reference.split(',')[1], 'base64'));
    }
    const afterHash = await saveFrame('moving-camera.png');
    const receipt = { representation: mesh ? 'textured_photogrammetry_mesh' : metadata.representation,
        source_asset_sha256: plyHash, source_asset: basename(scenePath),
        coordinate_frame: metadata.coordinate_frame ?? metadata.source?.coordinate_frame ?? 'ENU',
        coordinate_units: metadata.units ?? 'metres',
        source_scene_complete: metadata.complete ?? true,
        engine_sha256: await hash(enginePath), renderer, load_seconds: loadSeconds, camera: config,
        ...measurement, render_fps: measurement.frames/measurement.elapsed_seconds,
        image_sha256: firstHash, moving_image_sha256: afterHash, errors,
        requested_files: [...requestedFiles], requested_bytes: requestedBytes,
        forwarded_frames: forwarded,
        flight_qualified: false, installed_sensor_connected: false };
    await writeFile(join(output, 'result.json'), JSON.stringify(receipt, null, 2)+'\n');
    console.log(JSON.stringify({ ...receipt, frame_ms: undefined, png_export_ms: undefined }));
} finally {
    await browser?.close();
    server.closeAllConnections();
    await new Promise(done => server.close(done));
}
