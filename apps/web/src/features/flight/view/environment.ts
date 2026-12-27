import * as T from "three";
import {quadruped} from "./herd";
import { passage, span } from "../world/atlas";
import { highlands, solar } from "../world/landscape";
import {phase} from "../world/geography";
import { clamp, flat, moving, type Point } from "../world/space";
import type { Config, State, World } from "../control/pilot";

export const vec = (p: Point) => new T.Vector3(p.x, p.z, -p.y);
// Flat training props only. They are never added to the real campus catalogue.
export function training(scene:T.Scene) {
  const beacon = new T.Group();
  const ring = new T.Mesh(new T.RingGeometry(.34,.92,32),new T.MeshBasicMaterial({color:0xff6611,side:T.DoubleSide}));
  beacon.add(ring);
  const paint=new T.MeshBasicMaterial({color:0xfff9dd});
  for (const angle of [0,Math.PI/2]) {
    const bar=new T.Mesh(new T.PlaneGeometry(1.12,.24),paint);
    bar.rotation.z=angle;
    bar.position.z=.006;
    beacon.add(bar);
  }
  beacon.rotation.x=-Math.PI/2;
  const panels=[0,1].map(()=>{
    const panel=new T.Group();
    panel.add(new T.Mesh(new T.PlaneGeometry(3.3,2.25),
      new T.MeshStandardMaterial({color:0xbfc7d0,metalness:.35})));
    const tile=new T.PlaneGeometry(.5,.5);
    const silicon=new T.MeshStandardMaterial({color:0x12355c,roughness:.32});
    for (let x=0;x<6;x++) for (let y=0;y<4;y++) {
      const cell=new T.Mesh(tile,silicon);
      cell.position.set((x-2.5)*.533,(y-1.5)*.538,.012);
      panel.add(cell);
    }
    panel.rotation.x=-Math.PI/2;
    return panel;
  });
  const gate=new T.Mesh(new T.TorusGeometry(1.55,.085,10,48),
    new T.MeshBasicMaterial({color:0x32edce}));
  gate.layers.set(1); // spectator only, never in the optical feed
  scene.add(beacon,...panels,gate);
  return (s:State)=>{
    const next=s.armed && s.race?s.race.gates[s.race.next]:undefined;
    gate.visible=!!next;
    if(next){
      gate.position.copy(vec(next));
      const prior=s.race!.gates[s.race!.next-1]??s.origin;
      gate.lookAt(prior.x,next.z,-prior.y);
    }
    beacon.visible=false;
    for (const p of panels) p.visible=false;
    let n=0;
    for (const q of s.stops) {
      if (!q.look) continue;
      if (q.action==="beacon") {
        beacon.visible=true;
        beacon.position.set(q.look.x,.04,-q.look.y);
      }
      if (q.action==="panel" && n<panels.length) {
        const panel=panels[n++];
        panel.visible=true;
        panel.position.copy(vec(q.look));
      }
    }
  };
}
function actor(kind: number,variant?:string,lane?:number) {
  const group = new T.Group();
  const parts: T.Mesh[] = [];
  let shirt:T.MeshStandardMaterial|undefined;
  let fabric=0;
  const box = (x: number, y: number, z: number, w: number, h: number, d: number, color: number) => {
    const mesh = new T.Mesh(new T.BoxGeometry(w, h, d), new T.MeshStandardMaterial({ color }));
    mesh.position.set(x, y, z);
    mesh.castShadow = true;
    group.add(mesh);
    return mesh;
  };
  if (variant==="bus") {
    box(0,1.43,0,2.24,2.27,6.68,0xeee6d2);
    box(0,1.83,0,2.27,.92,6.72,0x293e47);
    box(0,.93,0,2.26,.52,6.71,0x237d7c);
    box(0,2.67,-.62,1.71,.23,2.75,0xdde3e5);
    for (const side of [-1,1]) {
      for (const z of [-2.06,2.06]) box(side*1.02,.42,z,.29,.84,.87,0x222229);
      for (const z of [-2.1,-.65,.8,2.18]) box(side*1.14,1.83,z,.04,.95,.075,0x192732);
      box(side*.84,.74,3.37,.31,.15,.04,0xffefbc);
    }
  } else if (kind === 3) {
    box(0, 0.55, 0, 1.5, 0.65, 3.3, variant==="parked"?0x354355:0xc9cbd2);
    box(0, 1.04, 0.1, 1.4, 0.56, 1.8, 0x324351);
    for (const k of [-1, 1]) for (const b of [-1, 1]) box(0.73 * k, 0.26, b, 0.18, 0.47, 0.52, 0x202126);
  } else if (kind === 4) {
    for (const k of [-1, 1]) parts.push(box(0.27 * k, 0, 0, 0.56, 0.045, 0.24, 0x504b3e));
  } else {
    const y = kind === 1 ? 1.28 : 1.18;
    const rounded=(parent:T.Object3D,x:number,h:number,z:number,w:number,length:number,d:number,
        color:number|T.MeshStandardMaterial,pivot=false)=>{
      const g=new T.CapsuleGeometry(.5,Math.max(0,length/w-1),3,9);
      g.scale(w,w,d);
      if(pivot) g.translate(0,-length/2,0);
      const mesh=new T.Mesh(g,typeof color==="number"?new T.MeshStandardMaterial({color}):color);
      mesh.position.set(x,h,z);
      mesh.castShadow=true;
      parent.add(mesh);
      return mesh;
    };
    rounded(group,0,y+.443,.017,.236,.295,.25,0xbd8560);
    rounded(group,0,y+.495,-.022,.255,.25,.255,kind===1?0x405771:kind===2?0x5a362b:0x312822);
    rounded(group,0,y+.29,0,.15,.17,.14,0xb07b57);
    shirt=rounded(group,0,y,0,.41,.68,.253,lane===undefined ?
      [0x397374,0xe1b449,0xb84b34][kind]:[0xe89731,0x288ea3,0xb74065][lane/2]).material;
    fabric=shirt.color.getHex();
    for (const k of [-1, 1]) {
      const leg=rounded(group,.091*k,y-.21,0,.156,.93,.165,0x293950,true);
      rounded(leg,0,-.909,.045,.119,.12,.25,0x252333);
      const arm=rounded(group,.212*k,y+.21,0,.133,.32,.143,shirt,true);
      rounded(arm,0,-.43,.04,.099,.325,.106,0xa37259).rotation.x=-.23;
      parts.push(leg,arm);
      if (kind === 1) {
        const wheel = new T.Mesh(
          new T.TorusGeometry(0.31, 0.034, 5, 16),
          new T.MeshStandardMaterial({ color: 0x29282a }),
        );
        wheel.position.set(0, 0.34, 0.57 * k);
        wheel.rotation.y = Math.PI / 2;
        group.add(wheel);
        box(0, 0.58, 0.32 * k, 0.06, 0.78, 0.06, 0x216975).rotation.x = -k * 0.66;
      }
    }
  }
  return { group, parts, shirt, fabric };
}
export function environment(scene: T.Scene, w: World) {
  const sky = new T.Mesh(
    new T.SphereGeometry(1800, 36, 24),
    new T.ShaderMaterial({
      uniforms: {
        high: { value: new T.Color() },
        low: { value: new T.Color() },
        sun: { value: new T.Vector3() },
        aurora:{value:0},
        orbital:{value:w.field.atlas?.design.orbital?1:0},
        openSky: { value: w.field.atlas?1:0 },
        cloud: { value: 0 },
        time: { value: 0 },
        day: { value: 1 },
      },
      vertexShader: `varying vec3 ray;
      void main(){ray=position;gl_Position=(projectionMatrix*vec4(mat3(viewMatrix)*position,1.)).xyww;}`,
      fragmentShader: `varying vec3 ray;
      uniform vec3 low,high,sun;uniform float aurora,cloud,time,day,openSky,orbital;
      float noise(vec2 p){vec2 i=floor(p);vec2 f=fract(p);f=f*f*(3.-2.*f);
        vec4 v=fract(sin(dot(i,vec2(47.,135.))+vec4(0.,47.,135.,182.))*2356.);
        return mix(mix(v.x,v.y,f.x),mix(v.z,v.w,f.x),f.y);}
      void main(){vec3 d=normalize(ray);float h=max(0.,d.y);
        vec2 p=d.xz*3./max(.07,h)+time*.011;
        // Integrate three thin cloud layers along the view ray.
        float density=0.;
        for(int i=0;i<3;i++){
          vec2 q=p*(1.+float(i)*.047)+vec2(.08,-.04)*float(i);
          float layer=smoothstep(.36,.85,noise(q)*.55+.29*noise(q*3.)+.16*noise(q*7.));
          density+=(1.-density)*layer*.52;
        }
        float g=max(0.,dot(d,sun));
        float climb=mix(pow(h,.55),1.-exp(-6.2*h),openSky);
        vec3 c=mix(low,high,climb);
        c+=day*vec3(1.,.69,.34)*(pow(g,14.)*.32+smoothstep(-.01,.012,sun.y)*(pow(g,1220.)*.8+smoothstep(.99984,.9999,g)));
        float billows=smoothstep(.24,.76,noise(p*.34)*.72+.28*density);
        float opacity=mix(cloud*density,max(cloud*density,billows*.72),openSky);
        vec3 vapor=vec3(.97,.965,1.)*day;
        if(openSky>.5){
          float setting=1.-smoothstep(.05,.57,sun.y);
          float rim=pow(g,7.)*(1.-density);
          vec3 warmth=mix(vec3(1.,.94,.76),vec3(1.,.49,.17),setting);
          vapor=day*(mix(vec3(.42,.57,.76),vec3(1.,.99,.93),.92-.64*density)+rim*warmth*.8);
          vapor=mix(vapor,low,.32*setting);
          c+=sqrt(day)*warmth*(.29*pow(g,9.)+.85*pow(g,91.)+1.25*pow(g,1480.))*(1.-cloud);
          c=mix(c,low,.12*(1.-smoothstep(.0,.25,h)));
        }
        if(orbital>.5){
          // Project the planet in a fixed celestial frame. Its rings cross
          // the near limb and pass behind the far limb as the camera turns.
          vec3 axis=normalize(vec3(.39,.31,-1.));
          vec3 right=normalize(cross(axis,vec3(0.,1.,0.)));
          vec2 plane=vec2(dot(d,right),dot(d,cross(right,axis)))/.138;
          vec2 uv=mat2(.954,-.30,.30,.954)*plane;
          float radius=length(uv);
          float edge=max(.001,fwidth(radius));
          float disk=1.-smoothstep(1.-edge,1.+edge,radius);
          vec3 n=normalize(vec3(uv,sqrt(max(.0001,1.-dot(uv,uv)))));
          float light=clamp(.41+dot(n,normalize(vec3(-.64,.73,.24))),0.,1.);
          float band=noise(vec2(n.x*3.+time*.014,n.y*19.));
          vec3 globe=mix(vec3(.22,.08,.55),vec3(1.45,.69,.36),light*(.75+band*.25));
          globe+=pow(1.-n.z,3.)*vec3(.52,.82,1.);
          float r=length(uv*vec2(1.,4.7));
          float aa=max(.004,fwidth(r));
          float ring=smoothstep(1.35-aa,1.36+aa,r)*(1.-smoothstep(2.02-aa,2.03+aa,r));
          ring*=.52+.23*cos(r*22.)+.14*cos(r*83.);
          float front=step(0.,dot(d,axis))*smoothstep(.015,.11,h);
          c+=front*vec3(.19,.115,.36)*exp(-2.0*abs(radius-1.));
          c=mix(c,globe,front*disk*.92);
          c=mix(c,vec3(1.45,1.03,.68),front*ring*(1.-disk*step(0.,uv.y)));
          // Stable angular coordinates keep the stars fixed during a pan.
          vec2 star=d.xz*118./max(.15,h+.36);
          float spark=noise(floor(star));
          float core=length(fract(star)-.5);
          c+=front*(1.-disk)*step(.956,spark)*(1.-smoothstep(.0,.17,core))*(1.2+.65*sin(time+spark*572.));
        }
        c=mix(c,vapor,opacity*smoothstep(.03,.25,h));
        c=mix(c,low,openSky*(1.-smoothstep(.0,.024,h)));
        float stripe=h-.42-.11*sin(d.x*4.+d.z*2.+time*.13);
        vec3 curtain=mix(vec3(.1,.88,.6),vec3(.63,.24,.97),smoothstep(.0,.25,stripe));
        c+=aurora*curtain*exp(-abs(stripe)*9.)*(.45+.55*noise(vec2(60.*d.x+time*.2,d.z*35.)));
        c+=step(.9975,noise(floor(d.xz*520./max(h,.05))))*smoothstep(.08,.3,h)*(1.-smoothstep(.02,.22,day));
        gl_FragColor=vec4(c,1.);
        #include <colorspace_fragment>
      }`,
      side: T.BackSide,
      depthWrite: false,
      depthTest: false,
    }),
  );
  sky.frustumCulled = false;
  sky.renderOrder = -9;
  const sun = new T.DirectionalLight(0xfff1da, 2);
  Object.assign(sun.shadow.camera, { left: -24, right: 24, top: 24, bottom: -24, near: 1, far: 154 });
  if(w.field.atlas) Object.assign(sun.shadow.camera,{left:-56,right:56,top:56,bottom:-56,far:310});
  sun.shadow.camera.updateProjectionMatrix();
  sun.shadow.mapSize.set(1024, 1024);
  sun.shadow.normalBias = 0.065;
  sun.shadow.bias = -0.00025;
  const hemi = new T.HemisphereLight(0xd9eeff, 0xac937f, 1.7);
  const fog = new T.FogExp2(0xe3eaf3, 0.003);
  scene.fog = fog;
  scene.add(sky, sun, sun.target, hemi);
  const atlas=w.field.atlas;
  if(atlas && atlas.design.coast!=="ocean" && atlas.design.relief>.055) scene.add(highlands(atlas.seed,atlas.design.relief,sky.material.uniforms,atlas.design.landform,atlas.design.snowpack,atlas.design.dry));
  const surfaces:T.InstancedMesh<T.BufferGeometry,T.MeshStandardMaterial | T.MeshToonMaterial>[]=[];
  scene.traverse(obj=>{
    if(obj instanceof T.InstancedMesh && obj.userData.shape && obj.userData.time && typeof obj.userData.total==="number") surfaces.push(obj);
  });
  const actors = w.actors.map((a,i) => a.animal && atlas?
    {...quadruped(a,atlas,i),parts:[] as T.Mesh[],shirt:undefined,fabric:0}:
    {...actor(a.kind,a.variant,a.lane),animate:undefined});
  for (const a of actors) scene.add(a.group);
  const lamps = new T.Group();
  const glow = new T.MeshBasicMaterial({ color: 0xffd884 });
  for (const a of w.actors.filter((a) => a.kind===3 && !a.variant)) {
    const p = vec(a.from);
    if (Math.abs(a.to.x-a.from.x)>Math.abs(a.to.y-a.from.y)) p.z-=2.4;
    else p.x+=2.4;
    const post = new T.Mesh(
      new T.CylinderGeometry(0.045, 0.08, 4, 6),
      new T.MeshStandardMaterial({ color: 0x353f49 }),
    );
    post.position.copy(p);
    post.position.y += 2;
    const top = new T.Mesh(new T.SphereGeometry(0.21, 8, 6), glow);
    top.position.copy(p);
    top.position.y += 4;
    lamps.add(post, top);
  }
  scene.add(lamps);
  const light = new T.PointLight(0xffca78, 0, 22);
  scene.add(light);
  const particles = new T.BufferGeometry(),
    pos = new Float32Array(3600);
  for (let i = 0; i < pos.length; i++) pos[i] = Math.random() * 36 - 18;
  particles.setAttribute("position", new T.BufferAttribute(pos, 3));
  const drops = new T.Points(
    particles,
    new T.PointsMaterial({ color: 0xe5f4ff, transparent: true, opacity: 0.62, size: 0.045, depthWrite: false }),
  );
  scene.add(drops);
  const target = new T.Mesh(
    new T.CylinderGeometry(0.28, 0.34, 0.8, 10),
    new T.MeshStandardMaterial({ color: 0xff6333, emissive: 0x7a1600 }),
  );
  scene.add(target);
  return {
    sun,
    fog,
    subjects:actors.map(a=>a.group),
    update(s: State, c: Config, focus: T.Vector3, garage: boolean,quality:number) {
      const weather = w.indoor ? "clear":c.weather,
        cloud = weather === "clear" ? 0.15 : weather === "cloud" ? 0.68 : 1;
      const daylight = garage ? 1 : s.light;
      const earth=atlas?.design.earth;
      const theta = ((s.day - 6) * Math.PI) / 12;
      const u = sky.material.uniforms;
      if(w.field.atlas) {
        solar(s.day,u.sun.value,earth,earth && phase(earth,c.art?.season,s.armed?s.flight:0),!!atlas?.design.landform);
      }
      else u.sun.value.set(Math.cos(theta), Math.sin(theta), 0.48).normalize();
      const golden=earth?clamp(1-Math.abs(u.sun.value.y-.048)*3,0,1)*clamp(1+u.sun.value.y*9,0,1):
        clamp(1 - Math.abs(s.day - 18) * 0.48, 0, 1) + clamp(1 - Math.abs(s.day - 6) * 0.55, 0, 1);
      u.day.value = daylight;
      u.time.value = s.t;
      u.cloud.value = cloud;
      const start=w.field.atlas?.design;
      const art=start && passage(start,s.p.y);
      const veil=start?.next?Math.max(0,1-Math.abs(s.p.y/span-1.5)*2):0;
      u.orbital.value=art?.orbital?1:0;
      u.aurora.value=(c.art?.aurora??art?.aurora)?1:0;
      u.high.value
        .set(c.art?.sky??art?.sky??0x499ade)
        .lerp(new T.Color(0x8298aa), cloud * 0.85)
        .multiplyScalar(daylight);
      u.low.value
        .set(art?.horizon??0xdaebf3)
        .lerp(new T.Color(0xffb071), golden)
        .multiplyScalar(0.06 + 0.94 * daylight);
      fog.color.copy(u.low.value);
      fog.density = weather === "fog"
          ? 0.044
          : weather === "storm"
            ? 0.021
            : weather === "snow"
              ? 0.016
              : weather === "rain"
                ? 0.009
                : 0.0028 + golden * 0.001;
      // A shallow dawn haze near the registered lake. No effect on
      // engineering telemetry or the collision surface.
      const lake=w.places.find(p=>p.en==="Lake");
      if (!garage && lake) {
        const dawn=clamp(1-Math.abs(s.day-6.1)/1.6,0,1);
        fog.density+=.008*dawn*clamp(1-flat(s.p,lake)/95,0,1)*clamp(1-s.p.z/21,0,1);
      }
      if(art){
        fog.density=Math.max(fog.density,art.landform?.0032+.001*art.haze:.00485+.005*art.haze);
        // Keep warm light at the horizon without tinting the whole valley.
        const clear=daylight*(1-.64*golden)*(1-cloud);
        if(!c.art?.sky) u.high.value.lerp(new T.Color(0x249bfc),.47*clear);
        // The fogged ground reaches the horizon at a grazing angle.
        // Both sides of that far edge must converge to the same colour.
        if(!art.orbital) u.low.value.lerp(u.high.value,.56*clear);
        const daylightHaze=new T.Color(0xbadfff).multiplyScalar(.18+.82*daylight);
        if(art.orbital){
          u.high.value.set(c.art?.sky??art.sky).multiplyScalar(.31+.69*daylight).lerp(daylightHaze,.29*cloud);
          u.low.value.set(art.horizon).multiplyScalar(.35+.58*daylight).lerp(u.high.value,.24+.35*cloud);
        } else {
          u.low.value.lerp(daylightHaze,.74*(1-.46*golden)*(1-cloud));
          u.high.value.lerp(new T.Color(0x409df1),.46*clamp(daylight*2,0,1)*(1-cloud)*(c.art?.sky?0:1));
          u.low.value.lerp(new T.Color(0xffdcaf).multiplyScalar(daylight),.49*golden*(1-cloud));
        }
        fog.color.copy(u.low.value);
        if(art.landform)fog.color.lerp(new T.Color(0xa6c4eb).multiplyScalar(daylight),.56*(1-cloud));
      }
      if(veil>0){
        const mist=new T.Color(0xfff4e5).multiplyScalar(.28+.66*daylight);
        // Keep the cloud bank near the valley floor. A uniform dense veil
        // washed the whole skyline into flat cutouts at cruise altitude.
        const altitude=clamp((s.p.z-9)/26,0,1);
        fog.density+=(.011-.008*altitude)*veil*veil;
        u.low.value.lerp(mist,.46*veil);
        fog.color.copy(u.low.value).lerp(u.high.value,.42*altitude*veil);
        u.cloud.value=Math.max(cloud,.8*veil);
      }
      sun.position.copy(focus).addScaledVector(u.sun.value, art?154:75);
      sun.target.position.copy(focus);
      sun.color.setHex(0xfff6e8).lerp(new T.Color(0xff9b4e), golden);
      const shade=Math.sin(focus.x*.044+s.t*.21)*Math.cos(focus.z*.037-s.t*.16)*cloud;
      sun.intensity = daylight * (2.45 - cloud * 1.45) * (1-.17*shade);
      if(art){
        const height=clamp(u.sun.value.y*8,0,1);
        sun.intensity=Math.sqrt(daylight)*height*((art.landform?5.45:3.51)-2.64*cloud)*(1-.21*shade);
        sun.color.setHex(0xfff4dc).lerp(new T.Color(0xffac5e),golden);
      }
      const snow=Math.max(art?.snowpack??0,s.snow??Number(weather==="snow")),wet=s.wet??Number(weather==="rain" || weather==="storm");
      for(const surface of surfaces) {
        const name=surface.userData.shape;
        const mat=surface.material;
        surface.userData.time.value=s.t;
        if(name==="dot") mat.emissive.setHex(0xffc071).multiplyScalar(.84+.28*Math.sin(2*s.t));
        if(name==="water" && mat instanceof T.MeshStandardMaterial)
          mat.roughness=quality>=2?.28:.62;
        surface.count=quality>=2?surface.userData.total:surface.userData.base;
        if(name==="pane") {
          surface.userData.day.value=clamp(.25+Math.sin(theta)*.75,0,1);
          surface.userData.precipitation.value=c.weather==="snow"?2:c.weather==="rain" || c.weather==="storm"?1:0;
        }
        if(name==="glass") mat.emissive.setHex(0xffce80).multiplyScalar((1-daylight)*1.38);
        if(name==="slab" || name==="crown" || name==="leaf") {
          mat.color.setScalar(1-wet*.28);
          mat.emissive.setScalar(snow*.54*daylight);
          if(mat instanceof T.MeshStandardMaterial) mat.roughness=.88-wet*.66;
        }
      }
      hemi.intensity = .25 + (art?Math.sqrt(daylight)*(1.63+.38*cloud):daylight*1.47);
      if(art?.orbital) hemi.intensity=Math.max(1.15,hemi.intensity);
      glow.color.setHex(daylight < 0.4 ? 0xffd784 : 0xb9b7ad);
      light.intensity = 0;
      let nearest = 22;
      for (const m of lamps.children)
        if (m.position.y > 3 && focus.distanceTo(m.position) < nearest) {
          nearest = focus.distanceTo(m.position);
          light.position.copy(m.position);
          light.intensity = (1 - daylight) * 65;
        }
      target.visible = !!s.stops[0]?.action && ["beacon", "drop"].includes(s.stops[0].action);
      if (target.visible) {
        target.position.copy(vec(s.stops[0]));
        target.position.y = 0.4;
      }
      drops.visible = ["rain", "storm", "snow"].includes(weather);
      if (drops.visible) {
        // Wrap precipitation in world space so it doesn't move with the chase camera.
        drops.position.copy(focus);
        drops.material.size = weather === "snow" ? 0.092 : 0.042;
        particles.setDrawRange(0, weather === "rain" ? 460 : 1200);
        for (let i = 0; i < pos.length; i += 3) {
          const snow = weather === "snow";
          const phase = i * 3.73 + (c.art?.reverse?-1:1)*s.t * (snow ? 2 : 15);
          pos[i + 1] = 18 - T.MathUtils.euclideanModulo(phase + focus.y, 36);
          pos[i] = 18 - T.MathUtils.euclideanModulo(i * 4.61 + s.t * c.wind * .3 + focus.x, 36);
          pos[i + 2] = 18 - T.MathUtils.euclideanModulo(i * 7.1367 + focus.z + (snow ? Math.sin(phase) : 0), 36);
        }
        particles.attributes.position.needsUpdate = true;
      }
      actors.forEach(({ group, parts, shirt, fabric, animate }, i) => {
        if(shirt) shirt.color.set(c.shirts?.[i]??fabric);
        const a = w.actors[i],
          p = moving(a, s.t);
        const distance = flat(p,s.p);
        group.visible = distance < 165;
        if (!group.visible) return;
        group.position.copy(vec(p));
        if(animate){
          const before=a.speed?moving(a,s.t-.12):p,next=a.speed?moving(a,s.t+.12):a.to;
          group.rotation.y=Math.atan2(next.x-before.x,before.y-next.y);
          animate(s.t);
          return;
        }
        group.lookAt(vec(a.speed===0?a.to:moving(a, s.t + 0.02)));
        if (distance > 85) return;
        parts.forEach((part, j) => {
          const sign=j===0 || j===3?1:-1;
          if (a.kind === 4) part.rotation.z=.55*Math.sin(s.t*5)*sign;
          else if(a.kind===1) part.rotation.x=j%2?-.96:.39*Math.sin(s.t*7)*sign;
          else {
            const stride=Math.min(.58,a.speed*.28);
            part.rotation.x=stride*Math.sin(s.t*(4.9+a.speed*1.54)+i*2.4)*sign;
          }
        });
      });
    },
  };
}
