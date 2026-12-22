import * as T from "three";

// Earth-fixed coordinates in metres. No part of this mask is a sensor input.
export async function groundMap(digest: string, signal: AbortSignal) {
  const get = async (name: string) => {
    const response = await fetch("/__campus/" + name, {signal, cache:"no-store"});
    if (!response.ok) throw new Error("Ground map unavailable");
    return response;
  };
  const registration = await (await get("registration.json")).json();
  const ground = registration.ground;
  if (registration.map !== digest || registration.frame !== "gazebo-enu"
    || registration.purpose !== "local-observer-only" || !ground
    || JSON.stringify(ground.bounds) !== "[-790,-795,557,583]") return;
  const bytes = await (await get("ground.png")).arrayBuffer();
  const hash = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),
    x => x.toString(16).padStart(2,"0")).join("");
  if (signal.aborted || hash !== ground.sha256) return;
  const data = await createImageBitmap(new Blob([bytes]), {colorSpaceConversion:"none", premultiplyAlpha:"none"});
  if (signal.aborted || data.width !== 4096 || data.height !== 4096) {
    data.close();
    return;
  }
  const map = new T.Texture(data);
  map.flipY = false;
  map.userData.openings = registration.openings;
  map.userData.closedPlaza = registration.closed_plaza === true;
  map.userData.curbs = ground.curb === "signed-metres";
  map.anisotropy = 4;
  map.needsUpdate = true;
  map.addEventListener("dispose", () => data.close());
  return map;
}

function sky() {
  const backdrop = new T.Mesh(new T.SphereGeometry(1,32,16),new T.ShaderMaterial({
    side:T.BackSide, depthTest:false, depthWrite:false,
    vertexShader:`
      varying vec3 ray;
      void main(){
        ray=position;
        gl_Position=(projectionMatrix*vec4(mat3(viewMatrix)*position,1.)).xyww;
      }`,
    fragmentShader:`
      varying vec3 ray;
      void main(){
        vec3 d=normalize(ray);
        float sun=max(0.,dot(d,normalize(vec3(31.,70.,26.))));
        vec3 air=mix(vec3(.74,.813,.856),vec3(.152,.395,.701),pow(max(d.y,0.),.57));
        air+=vec3(1.,.845,.635)*(.23*pow(sun,9.)+.64*pow(sun,240.));
        gl_FragColor=vec4(air,1.);
        #include <colorspace_fragment>
      }`,
  }));
  backdrop.frustumCulled = false;
  backdrop.renderOrder = -10;
  backdrop.raycast = () => {};
  return backdrop;
}

// Presentation layer for the campus atlas in tools/haining/build_campus.py.
// All patterns use fixed world coordinates. Sensor meshes and raycasts stay unchanged.
// A fixed sun pass covers the campus outside the aircraft's moving shadow.
// Render the registered mesh once, without billboards, the sky or the vehicle.
export function sunCamera(bounds: T.Box3, direction: T.Vector3) {
  const center = bounds.getCenter(new T.Vector3());
  const radius = bounds.getSize(new T.Vector3()).length() * .5;
  const camera = new T.OrthographicCamera();
  camera.position.copy(direction).setLength(radius+2).add(center);
  camera.up.set(0,0,-1);
  camera.lookAt(center);
  camera.updateMatrixWorld();
  const {min,max} = bounds.clone().applyMatrix4(camera.matrixWorldInverse);
  camera.left = min.x-1;
  camera.right = max.x+1;
  camera.top = max.y+1;
  camera.bottom = min.y-1;
  camera.near = -max.z-1;
  camera.far = -min.z+1;
  camera.updateProjectionMatrix();
  return camera;
}

function daylight(tiles: T.Mesh[], owner: T.Material) {
  const sunClip = {value:new T.Matrix4()};
  const sunStep = {value:new T.Vector3()};
  // Even a skipped sampling branch must bind a compatible shadow texture.
  // A null sampler2DShadow silently drops every terrain draw on ANGLE.
  const emptyDepth = new T.DepthTexture(1,1,T.UnsignedShortType);
  emptyDepth.compareFunction = T.LessEqualCompare;
  emptyDepth.needsUpdate = true;
  owner.addEventListener("dispose", () => emptyDepth.dispose());
  const sunDepth = {value:emptyDepth};
  let target: T.WebGLRenderTarget | undefined;
  let canvas: HTMLCanvasElement | undefined;
  let unavailable = false;
  function release() {
    canvas?.removeEventListener("webglcontextlost",release);
    target?.dispose();
    target = undefined;
    sunDepth.value = emptyDepth;
    sunStep.value.set(0,0,0);
  }
  owner.addEventListener("dispose",release);
  const sunlightDirection = new T.Vector3();
  function bake(renderer:T.WebGLRenderer, direction:T.Vector3) {
    if (target && sunlightDirection.angleTo(direction) > .04) release();
    if (target || unavailable || !tiles.length) return;
    sunlightDirection.copy(direction).normalize();
    const bounds = new T.Box3();
    const casters = new T.Scene();
    const depth = new T.MeshBasicMaterial({colorWrite:false,side:T.DoubleSide});
    for (const tile of tiles) {
      bounds.union(tile.geometry.boundingBox!.clone().applyMatrix4(tile.matrixWorld));
      const mesh = new T.Mesh(tile.geometry,depth);
      mesh.matrixAutoUpdate = false;
      mesh.matrix.copy(tile.matrixWorld);
      casters.add(mesh);
    }
    const camera = sunCamera(bounds,direction);
    const size = Math.min(renderer.capabilities.maxTextureSize,4096);
    const texture = new T.DepthTexture(size,size,T.UnsignedShortType);
    texture.compareFunction = T.LessEqualCompare;
    texture.magFilter = texture.minFilter = T.LinearFilter;
    target = new T.WebGLRenderTarget(size,size,{format:T.RedFormat,depthTexture:texture});
    const previous = renderer.getRenderTarget();
    try {
      renderer.setRenderTarget(target);
      const gl = renderer.getContext();
      if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) {
        unavailable = true;
        release();
        return;
      }
      renderer.render(casters,camera);
      sunClip.value.multiplyMatrices(camera.projectionMatrix,camera.matrixWorldInverse);
      const width = Math.max(camera.right-camera.left,camera.top-camera.bottom);
      sunStep.value.set(1/size,width/size,1/(camera.far-camera.near));
      sunDepth.value = texture;
      canvas = renderer.domElement;
      // Dispose with the old renderer's resource table, before Three installs
      // the replacement GL context. Rebuild the depth map on the next draw.
      canvas.addEventListener("webglcontextlost",release);
    } finally {
      renderer.setRenderTarget(previous);
      depth.dispose();
    }
  }
  return {bake,release,uniforms:{sunClip,sunStep,sunDepth,sunlightDirection:{value:sunlightDirection}}};
}

const sunlight = T.ShaderChunk.lights_fragment_begin.replace(
  /getShadow\( directionalShadowMap\[ i \][^)]*\)/,
  "campusShadow($&, vDirectionalShadowCoord[ i ])",
);

const surfaces = `
uniform float seconds;
uniform vec3 precipitation;
uniform sampler2D land;
uniform bool curbs;
uniform bool reflecting;
uniform bool mirrored;
uniform sampler2D reflectionMap;
uniform mat4 reflectionClip;
varying vec3 campusPos;
varying vec4 bay;
varying vec3 planeNormal;
uniform highp sampler2DShadow sunDepth;
uniform vec3 sunlightDirection;
uniform mat4 sunClip;
uniform vec3 sunStep;
float campusShadow(float local, vec4 coord) {
  vec3 nearUV = abs(coord.xyz/coord.w-.5);
  float blend = reflecting ? 1. : smoothstep(.30,.48,max(max(nearUV.x,nearUV.y),nearUV.z));
  if (blend<=0. || sunStep.x<=0.) return local;
  vec3 world = vec3(campusPos.x,campusPos.z,-campusPos.y);
  vec3 normalWorld = vec3(planeNormal.x,planeNormal.z,-planeNormal.y);
  // Move the lookup, never the silhouette. A grazing surface needs a
  // larger receiver offset than the level paths under trees.
  float facing = dot(normalWorld,sunlightDirection);
  world += normalWorld*sign(facing)*(1.-abs(facing))*sunStep.y*1.24;
  vec3 uv = (sunClip*vec4(world,1.)).xyz*.5+.5;
  uv.z -= (.071+sunStep.y*.58)*sunStep.z;
  vec2 tap = vec2(.35,.18)*sunStep.x;
  float visibility = .25*(texture(sunDepth,uv+vec3(tap,0.))
    +texture(sunDepth,uv-vec3(tap,0.))
    +texture(sunDepth,uv+vec3(-tap.y,tap.x,0.))
    +texture(sunDepth,uv-vec3(-tap.y,tap.x,0.)));
  return mix(local,visibility,blend);
}
float grain(vec2 x) {
  vec3 v = fract(vec3(x.xyx) * vec3(.1031, .1030, .0973));
  v += dot(v, v.yzx + 33.33);
  return fract((v.x + v.y) * v.z);
}
// Filter both edges of each mortar joint at the actual pixel footprint.
// Use the same elevation reference for both sides of every corner.
float joint(float d, float width, float radius) {
  return smoothstep(-width-radius,-width+radius,d)-smoothstep(width-radius,width+radius,d);
}
vec3 masonry(vec3 c, vec2 xy, vec2 size, float contrast) {
  vec2 p = xy / size;
  vec2 aa = max(.0001+fwidth(xy)*.53,vec2(.0007));
  p.x += .5 * mod(floor(p.y), 2.);
  vec2 d = (.5 - abs(fract(p) - .5)) * size;
  float seam = max(joint(d.x,.004,aa.x),joint(d.y,.004,aa.y));
  float fade = 1. - smoothstep(.14,.52,max(aa.x/size.x,aa.y/size.y));
  float tone = grain(floor(p)) - .5;
  // Fired faces vary within a course. Filter the small relief out before
  // it can sparkle during a pan. The joint itself remains perfectly linear.
  vec2 micro=xy*vec2(92.,146.);
  vec2 f=smoothstep(vec2(0.),vec2(1.),fract(micro));
  vec2 base=floor(micro);
  float fleck=mix(mix(grain(base),grain(base+vec2(1.,0.)),f.x),
    mix(grain(base+vec2(0.,1.)),grain(base+1.),f.x),f.y)-.5;
  float relief=joint(d.y-.006,.0017,aa.y)*sign(.5-fract(p.y));
  float grit= .19*fleck*(1.-smoothstep(.002,.008,max(aa.x,aa.y)));
  return c * (1.+fade*(.134*tone+contrast*seam+.108*relief+grit*(1.-seam)));
}
float noiseAt(vec2 p){
  vec2 a=floor(p), f=smoothstep(vec2(0.),vec2(1.),fract(p));
  return mix(mix(grain(a),grain(a+vec2(1.,0.)),f.x),
             mix(grain(a+vec2(0.,1.)),grain(a+1.),f.x),f.y);
}
vec3 lake(vec3 p, vec3 color, float shore) {
  vec2 xy = p.xy;
  float footprint = length(fwidth(xy));
  float drift = noiseAt(xy*.65 + seconds*.055);
  float swell = noiseAt(xy*.21-vec2(.053,.039)*seconds);
  vec2 offset = xy + 1.65*vec2(swell-.5,drift-.5);
  vec3 phase = vec3(dot(offset,vec2(3.7,7.2)),dot(offset,vec2(-6.,15.)),dot(offset,vec2(21.,34.)));
  float crosswind = noiseAt(xy.yx*.94+vec2(-.14,.07)*seconds);
  phase += vec3(.78,-1.13,1.84)*seconds + vec3(7.*swell+3.*drift,
              8.*drift+4.*crosswind,9.*crosswind-5.*swell);
  // At a grazing angle avoid a repeated screen-space comb when the
  // small waves disappear. Keep the longer cross-swell in the normal.
  vec2 wind = vec2(noiseAt(xy*vec2(.85,.44)+vec2(.27,-.06)*seconds),
                   noiseAt(xy*vec2(.36,.83)-vec2(.11,.25)*seconds))-.5;
  vec3 ripples = sin(phase)*(1.-smoothstep(vec3(.11),vec3(.49),fwidth(phase)*.159155));
  vec2 slope = vec2(.045*ripples.x+.032*ripples.y,.046*ripples.y+.037*ripples.z);
  vec3 n = normalize(vec3(slope+.125*wind*(1.-smoothstep(.45,1.72,footprint)),1.));
  vec3 v = normalize(vec3(cameraPosition.x,-cameraPosition.z,cameraPosition.y)-p);
  float fresnel = pow(1.-max(0.,dot(n,v)),3.);
  vec3 r = reflect(-v,n);
  float glint = pow(max(0.,dot(r,normalize(vec3(31.,-26.,70.)))),210.);
  vec3 depth = mix(vec3(.039,.123,.13),vec3(.087,.18,.139),shore);
  vec3 base = mix(depth,clamp(color,0.,.42),.04)*(.91+.12*drift+.06*swell+.035*ripples.x);
  vec3 sky = mix(vec3(.57,.69,.74),vec3(.163,.39,.58),clamp(r.z,0.,1.));
  vec3 reflected = sky;
  if (mirrored) {
    vec4 clip = reflectionClip*vec4(p.x,p.z,-p.y,1.);
    vec2 uv = clip.xy/max(.001,clip.w)*.5+.5;
    uv += vec2(n.x,n.y)*vec2(.061,.088);
    vec2 border=min(uv,1.-uv);
    float blend=smoothstep(.002,.04,min(border.x,border.y));
    vec2 spread=vec2(.46/640.,.46/360.);
    vec3 panorama=.25*(texture2D(reflectionMap,uv+spread).rgb
      +texture2D(reflectionMap,uv-spread).rgb
      +texture2D(reflectionMap,uv+spread*vec2(-1.,1.)).rgb
      +texture2D(reflectionMap,uv+spread*vec2(1.,-1.)).rgb);
    reflected=mix(sky,panorama,blend*.92);
  }
  return mix(base,reflected,.18+.72*fresnel) + vec3(.82,.69,.48)*glint;
}
// Court centres and orientation come from the local aerial image in the
// same ENU grid. Paint and joints fade with pixel size during a flyover.
vec3 courts(vec3 color,vec2 local,vec2 cell,vec2 count,bool tennis,float aa) {
  vec2 block=local/cell+count*.5;
  if(any(lessThan(block,vec2(0.))) || any(greaterThanEqual(block,count))) return color;
  vec2 q=abs(fract(block)-.5)*cell;
  vec2 edge=(tennis ? vec2(5.485,11.885) : vec2(7.48,13.97))-q;
  float inset=min(edge.x,edge.y);
  float line=min(abs(inset),q.y);
  float extra;
  vec3 pitch;
  float fade=1.-smoothstep(.26,1.3,aa);
  if(tennis){
    extra=min(abs(q.x-4.115),min(abs(q.y-6.4)+max(0.,q.x-4.115),
        q.x+max(0.,q.y-6.4)));
    line=min(line,extra);
    pitch=mix(vec3(.131,.242,.409),vec3(.079,.122,.191),smoothstep(-aa,aa,inset));
  }else{
    float arc=length(vec2(q.x,q.y-12.4));
    float paint=min(2.43-q.x,q.y-8.17);
    line=min(line,min(abs(paint),min(abs(length(q)-1.8),abs(arc-6.7))));
    pitch=mix(vec3(.592,.268,.172),vec3(.093,.327,.238),smoothstep(-aa,aa,inset));
    pitch=mix(pitch,vec3(.56,.294,.203),smoothstep(-aa,aa,max(paint,1.8-length(q))));
  }
  float coat=joint(line,.041,aa)*fade*smoothstep(-.14-aa,-.04+aa,inset);
  return mix(color,mix(pitch,vec3(.86,.84,.76),coat),.95);
}
// South library: the stone and trim come from the rectified photograph.
// Resolve narrow frames in its own coordinates, even from a grazing view.
vec3 entrance(vec2 q, vec3 source, vec3 pos, vec3 normal) {
  vec2 aa=max(vec2(.09),.55*fwidth(q));
  vec3 eye=normalize(vec3(cameraPosition.x,-cameraPosition.z,cameraPosition.y)-pos);
  vec3 ray=reflect(-eye,normal);
  float sky=smoothstep(-.16,.3,ray.z);
  float slant=pow(1.-min(1.,abs(dot(normal,eye))),3.);
  float green=noiseAt(vec2(ray.x,ray.z)*15.+.37*pos.xz);
  vec3 light=mix(vec3(.023,.043,.034),vec3(.136,.236,.325),sky)*(.66+.53*green);
  light+=slant*vec3(.06,.086,.11);
  float y=q.y-.006*(q.x-445.);
  if (y>185. && y<287.) {
    // The end windows are slightly closer together than the middle ones.
    const float centers[9]=float[9](87.,176.,265.,357.,445.5,535.,629.,718.,807.);
    int index=int(clamp(floor((q.x-40.)/90.),0.,8.));
    float u=q.x-centers[index];
    float v=y-238.;
    float horizontal=abs(mod(v+9.65,19.3)-9.65);
    float frame=max(joint(u,1.21,aa.x),joint(horizontal,1.44,aa.y));
    vec2 inside=smoothstep(-aa,aa,vec2(23.7,39.2)-abs(vec2(u,v)));
    float outline=max(joint(abs(u)-22.6,1.3,aa.x),joint(abs(v)-38.,1.4,aa.y));
    vec3 pane=mix(source*.85,light,.52);
    vec3 sash=mix(pane,vec3(.033,.016,.013),max(frame,outline));
    return mix(source,sash,inside.x*inside.y);
  }
  if (y>338.) {
    float x=abs(q.x-444.);
    float opening=151.5-length(vec2(x,min(0.,y-505.)));
    float d=min(min(98.2-x,opening),476.-y);
    float w=max(aa.x,aa.y);
    float surround=joint(d+3.3,2.35,w);
    float rim=joint(d+6.5,.73,w);
    float key=smoothstep(7.,10.,x)+smoothstep(357.,361.,y);
    source*=1.+min(1.,key)*(.21*surround-.28*rim);
    if(d > -w) {
      float bar=min(abs(x-23.),abs(x-28.));
      float frame=max(joint(bar,1.02,aa.x),joint(y-388.,1.25,aa.y));
      frame=max(frame,joint(d-2.,1.9,w));
      vec3 glass=source*.65+light*.31;
      glass=mix(glass,vec3(.051,.04,.03),frame);
      return mix(source,glass,smoothstep(-w,w,d));
    }
    // Restore reflected daylight in the six shadowed sidelights.
    if (y>359. && y<475.) {
      float center=q.x<320. ? (q.x<129. ? 84. : q.x<219. ? 173. : 262.) :
                   (q.x<670. ? 628. : q.x<758. ? 718. : 808.);
      vec2 inset=smoothstep(-aa,aa,vec2(22.7-abs(q.x-center),min(y-360.,474.-y)));
      float reflection=.38+.18*noiseAt(vec2(center*.071,pos.z*.65));
      vec3 panel=min(source,vec3(.025,.035,.03))+light*(reflection+.31*slant);
      panel*=1.-.57*joint(q.x-center,.87,aa.x);
      source=mix(source,panel,inset.x*inset.y);
    }
  }
  return source;
}

vec3 wallFinish(vec2 wall, float kind) {
  if (kind>5.5)
    return masonry(vec3(.553,.466,.354)*(.939+.105*noiseAt(wall*.8)),wall,vec2(.81,.39),-.35);
  vec3 fired=kind<4.5 ? vec3(.33,.127,.073) : vec3(.315,.141,.087);
  fired*=.945+.097*noiseAt(wall*.68);
  return masonry(fired*(.72+.28*smoothstep(0.,1.03,wall.y)),wall,vec2(.246,.082),.43);
}
vec3 detail(vec3 color, vec2 atlas) {
  vec3 p = campusPos;
  vec2 coords=vec2(p.x+790.,583.-p.y)/vec2(1347.,1378.);
  if (reflecting && p.z < .025) discard;
  vec4 surfaceMap = texture2D(land,coords);
  vec3 zone = surfaceMap.rgb;
  if (abs(p.z+.026)<.001 && atlas.x>1741. && atlas.y>3414.) return lake(p,color,zone.b);
  bool horizontal = abs(planeNormal.z)>.94;
  // Station 160. The grey pedestrian strip is set into warm brick aprons.
  // Do not let the plaza or an approach road paint the feet of the walls.
  vec2 street=mat2(1.,.012,-.012,1.)*(p.xy-vec2(43.,-25.5));
  // The southern arcade projects into the west mouth. At the east end
  // the opposite row steps south. Keep both gutters clear of the jambs.
  float end=min(street.x+38.25,38.45-street.x);
  float outside=abs(street.y)-8.52;
  if (horizontal && abs(p.z)<.052 && end>0. && outside<0.) {
    float west=1.-smoothstep(14.,25.,p.x);
    float east=smoothstep(52.,65.,p.x);
    float curb=abs(street.y)-2.58+.84*west+.66*east;
    float aa=max(.004,.53*fwidth(curb));
    vec3 sets=masonry(vec3(.189,.192,.186),street,vec2(.189,.112),-.49);
    vec3 apron=masonry(vec3(.394,.128,.068),street.yx,vec2(.232,.11),.42);
    vec3 laid=mix(sets,apron,smoothstep(-aa,aa,curb));
    float groove=joint(curb,.052,aa);
    float slits=joint((fract(street.x/.085)-.5)*.085,.012,aa);
    float visible=1.-smoothstep(.017,.065,length(fwidth(street)));
    laid=mix(laid,vec3(.071,.068,.062)*(1.-.71*slits*visible),groove);
    float border=min(end,-outside);
    float across=max(.004,.53*fwidth(border));
    vec3 coping=masonry(vec3(.311,.288,.252),street,vec2(.235,.615),-.36);
    laid=mix(coping,laid,smoothstep(.235-across,.235+across,border));
    return laid*(.935+.093*noiseAt(street*.87));
  }
  vec2 paving = mat2(1.,.0154,-.0154,1.) * (p.xy - vec2(5.1,10.7));
  bool court = all(greaterThanEqual(paving,vec2(0.))) && all(lessThan(paving,vec2(15.12,30.24)));
  bool plaza = abs(p.z)<.016 && p.x > -90. && p.x < 45. && p.y > -70. && p.y < 52.;
  bool arcade = paving.x > 14.9 && paving.x < 68. && p.y > 10.1 && p.y < 15.4;
  // Follow the two mapped eastern library edges and retain the tree verge.
  float apron = p.x - max(-2.3-.014*(p.y-23.8),-2.3+1.06*(p.y-23.8));
  bool library = p.y>11. && p.y<53. && apron>-.1 && apron<4.75;
  if (horizontal && (((court || arcade || library) && abs(p.z)<.052) || plaza)) {
    vec2 g = abs(fract(paving / vec2(5.04,7.56) + .5) - .5) * vec2(5.04,7.56);
    float red = library ? 0. : 1. - smoothstep(.066,.088+fwidth(paving.x),min(g.x,g.y));
    float luma = dot(color, vec3(.26,.62,.12));
    vec3 rock = mix(vec3(.65,.565,.44),vec3(.34,.148,.092),red);
    color = mix(color, rock * (.68 + .59*luma),.88);
    return masonry(color,paving,vec2(.63,.315),-.36);
  }
  if (horizontal && p.z<.05) {
    // Do not multiply a deep shadow from the aerial photograph by
    // another full-strength shadow from the live building.
    float low = 1.-smoothstep(.008,.066,dot(color,vec3(.26,.62,.12)));
    color=mix(color,vec3(.098,.114,.057)*(.85+.23*noiseAt(p.xy*.94)),.86*low);
    float grass = smoothstep(.008,.065,color.g - max(color.r*.91,color.b));
    float verge = smoothstep(17.,20.5,p.x) * (1.-smoothstep(70.,73.,p.x))
      * smoothstep(1.,6.5,p.y) * (1.-smoothstep(10.1,11.,p.y));
    if (p.y>12. && p.y<53. && apron>4.74 && paving.x<0.) {
      verge = max(verge, smoothstep(12.,16.,p.y)*(1.-smoothstep(46.,53.,p.y)));
    }
    grass = max(grass,verge);
    float light = clamp(dot(color,vec3(.26,.62,.12)),.045,.6);
    vec3 lawn = vec3(.61,1.,.265) * (.084+.52*light);
    float fleck = grain(floor(p.xy*35.));
    float tuft = grain(floor(p.xy*8.));
    float blade = (fleck-.5)*.85*(1.-smoothstep(.03,.13,length(fwidth(p.xy))));
    float contact = 1.-.42*zone.b*zone.b;
    float rough = noiseAt(p.xy*.35)*.16 + noiseAt(p.xy*2.3)*.09;
    float edgeM = (surfaceMap.a*255.-128.)/52.;
    float edgeAA=clamp(.58*fwidth(edgeM),.026,.38);
    // The signed vector boundary, not a threshold on the low resolution
    // type mask, determines the outside edge of pavement on diagonals.
    float pavement = curbs ? smoothstep(-edgeAA,edgeAA,edgeM)*smoothstep(.003,.16,zone.r)
                            : smoothstep(.16,.44,zone.r);
    pavement*=1.-verge;
    float footprint=clamp(.53*length(fwidth(p.xy)),.01,2.);
    if (p.x > -205. && p.x < 240. && p.y > 205. && p.y < 442.) {
      mat2 north = mat2(1.,.005,-.005,1.);
      mat2 west = mat2(1.,.016,-.016,1.);
      // The east block shows three columns by six rows in the aerial,
      // distinct from the four courts along the north of the track.
      color=courts(color,north*(p.xy-vec2(135.5,310.85)),vec2(17.48,33.18),
                   vec2(3.,6.),false,footprint);
      color=courts(color,north*(p.xy-vec2(41.66,407.21)),vec2(18.1,31.71),
                   vec2(4.,1.),false,footprint);
      color=courts(color,north*(p.xy-vec2(-73.37,298.17)),vec2(18.28,36.6),
                   vec2(2.,1.),true,footprint);
      color=courts(color,west*(p.xy-vec2(-159.83,289.68)),vec2(18.97,38.61),
                   vec2(4.,2.),true,footprint);
      color=courts(color,north*(p.xy-vec2(198.4,230.95)),vec2(18.,35.),
                   vec2(3.,1.),true,footprint);
      vec2 field=west*(p.xy-vec2(-158.45,381.45));
      vec2 end=abs(field);
      float stripe=min(34.-end.x,51.-end.y);
      if(stripe> -2.1){
        float outer=abs(min(20.16-end.x,end.y-34.5));
        float inner=abs(min(9.16-end.x,end.y-45.5));
        float paint=min(min(abs(stripe),end.y),min(min(outer,inner),abs(length(field)-9.15)));
        float spot=length(vec2(end.x,end.y-40.));
        float arc=abs(spot-9.15);
        paint=min(paint,min(min(spot,length(field))-.048,max(arc,end.y-34.5)));
        paint=min(paint,abs(length(vec2(34.,51.)-end)-1.));
        vec3 turf=vec3(.052,.164,.035)*(.92+.09*cos(field.y*.96));
        color=mix(color,mix(turf,vec3(.81,.82,.708),joint(paint,.063,footprint)
                                     *smoothstep(-.18,.03,stripe)),.94);
      }
    }else if (p.x < -596. && p.y < -88. && p.y> -130.){
      color=courts(color,p.xy-vec2(-609.32,-108.98),vec2(17.24,35.56),vec2(1.),true,footprint);
    }
    float roadAA=clamp(.56*fwidth(zone.r),.009,.118);
    float road = smoothstep(.749-roadAA,.749+roadAA,zone.r);
    // The mapped running oval has ~83 m straights. Lane count, surface
    // finish and the cut of the grass are inferred, never used for pose.
    vec2 field = mat2(1.,.0049,-.0049,1.)*(p.xy-vec2(49.26,298.3));
    float radius = length(vec2(field.x,max(0.,abs(field.y)-41.5)));
    float dist = 43.2-radius;
    // The western hardstanding meets the curve at a clipped corner.
    float westApron = min(min(field.x+49.,-field.x),69.-abs(field.y));
    westApron=min(westApron,(113.-abs(field.x)-abs(field.y))*.7071);
    float boundary = max(dist,westApron);
    if (boundary > -footprint) {
      float width = clamp(footprint,.009,.65);
      float line = abs(fract(dist/1.22+.5)-.5)*1.22;
      float lane = joint(line,.026,width)*smoothstep(-.1-width,.01,dist)
                        *(1.-smoothstep(9.76,9.81+width,dist));
      float stripe = min(min(33.44-abs(field.x),54.5-abs(field.y)),dist-9.76);
      float sideline = joint(stripe-.68,.044,width);
      vec3 track = mix(vec3(.345,.082,.046),vec3(.88,.78,.65),lane);
      vec3 turf = vec3(.158,.274,.071)*(.96+.06*cos(field.y*.53))+.124*sideline;
      float speckle = (grain(floor(field*30.))-.5)*(1.-smoothstep(.025,.094,footprint));
      vec3 ground = mix(track,turf,smoothstep(-width,width,stripe));
      float drain=joint(boundary-.085,.074,width);
      ground=mix(ground,vec3(.203,.174,.139),drain*.67);
      return mix(color,ground*(.875+rough+speckle*.12),.981*smoothstep(-width,width,boundary));
    }
    float pitch = smoothstep(.22,.34,zone.g)*(1.-smoothstep(.45,.58,zone.g));
    if (pavement > .001) {
      vec3 slab = masonry(vec3(.442,.397,.324),paving,vec2(.59,.295),-.45);
      float grit = (grain(floor(p.xy*61.))-.5)*(1.-smoothstep(.022,.09,length(fwidth(p.xy))));
      float fade=1.-smoothstep(.16,.75,length(fwidth(p.xy)));
      float gutter=curbs ? (1.-smoothstep(.19,.43,abs(edgeM-.32)))*fade : 0.;
      float darkBand=curbs ? (1.-smoothstep(.09,.27,abs(edgeM-1.26)))*.055 : 0.;
      vec3 asphalt = vec3(.144,.148,.152)*(.78+.63*grit+rough-.17*gutter-darkBand);
      asphalt+=.019*(noiseAt(p.xy*4.)-.5)*fade;
      // The sports plaza has red paving within a pale square border,
      // as seen from the outdoor entrance at station 184.
      if (p.y>178. && p.y<394. && p.x> -96. && p.x<2. && zone.r<.59) {
        vec2 local=mat2(1.,.006,-.006,1.)*(p.xy-vec2(-30.7,226.9));
        vec2 gap=abs(fract(local/4.25+.5)-.5)*4.25;
        float accent=joint(min(gap.x,gap.y),.128,footprint);
        slab=mix(masonry(vec3(.378,.151,.095),local,vec2(.32,.16),.31),
                 vec3(.635,.566,.475),accent);
      }
      // A little gravel variation across long uninterrupted asphalt.
      asphalt*=.945+.115*noiseAt(p.xy*.64)+.088*(noiseAt(p.xy*11.)-.5)*
                (1.-smoothstep(.025,.12,footprint));
      float lot=smoothstep(.05,.115,zone.g)*(1.-smoothstep(.16,.24,zone.g));
      // Avoid projecting parked vehicles or baked tree shadows into the
      // surface. Preserve a small tonal cue for photographed parking bays.
      asphalt*=1.+lot*.18*(dot(color,vec3(.26,.62,.12))-.22);
      vec3 path = mix(slab,asphalt,road);
      if(curbs){
        float rim = 1.-smoothstep(.087,.139+fwidth(edgeM)*.36,abs(edgeM-.106));
        vec2 grad=vec2(texture2D(land,coords+vec2(1./4096.,0.)).a-surfaceMap.a,
                       texture2D(land,coords+vec2(0.,1./4096.)).a-surfaceMap.a);
        float joint=abs(fract((abs(grad.x)>abs(grad.y)?p.y:p.x)/.82)-.5);
        vec3 kerb=vec3(.432,.398,.335)*(.8+.2*smoothstep(.005,.022,joint)+.28*grit);
        path=mix(path,kerb,rim*fade);
      }
      color=mix(color,path*(.916+.125*dot(color,vec3(.26,.62,.12))),.993*pavement);
    }
    // Untagged infill keeps photo-derived grass versus pale hardscape.
    // Bound the influence of shadows already baked into the aerial image.
    // Filter only transitions between inferred finishes. The signed curb
    // and the surveyed sports surfaces have their own metric boundaries.
    float cover=zone.g;
    if (zone.g>.62 && zone.r<.02) {
      vec2 sampleStep = vec2(1.34/4096.,0.);
      vec4 adjacent = vec4(texture2D(land,coords+sampleStep.xy).g,
                           texture2D(land,coords-sampleStep.xy).g,
                           texture2D(land,coords+sampleStep.yx).g,
                           texture2D(land,coords-sampleStep.yx).g);
      cover=.4*cover+.15*dot(mix(vec4(cover),adjacent,step(.62,adjacent)),vec4(1.));
    }
    float unknown=smoothstep(.55,.625,cover)*(1.-smoothstep(.78,.90,cover));
    float bare=unknown*(1.-pavement)*(1.-pitch);
    if (bare>.001) {
      vec3 tile=masonry(vec3(.363,.337,.278),paving,vec2(.62,.31),-.34);
      color=mix(color,tile*(.81+.25*light+rough),bare*(1.-verge)*.955);
      grass=mix(grass,verge,bare);
    }
    // Keep the surveyed pitch and its markings independent of the lawn.
    float planted=smoothstep(.735,.942,cover);
    grass = max(grass,planted)*(1.-pavement)*(1.-pitch);
    lawn=mix(lawn,vec3(.105,.171,.048)*(.795+.56*light+.18*noiseAt(p.xy*.15)),
             .946*max(planted,bare));
    float shade = (tuft-.5)*(1.-smoothstep(.06,.19,footprint));
    vec3 turf = lawn * (.86 + .28*shade + rough + blade);
    return mix(color,turf,grass*.978)*contact;
  }
  if (atlas.x>1706. && atlas.x<1712. && atlas.y>3415. && atlas.y<3440.) {
    vec2 wood=vec2((p.x+p.y)*39.+sin(4.*p.z),p.z*2.);
    float fibre=mix(noiseAt(wood),.51,smoothstep(.21,1.32,length(fwidth(wood))));
    return mix(vec3(.105,.073,.042)*(.48+.88*fibre),color,.18);
  }
  if (atlas.x>1049. && atlas.x<1134. && atlas.y>3621. && atlas.y<3689.)
  {
    vec2 tuft=p.xy+p.z*vec2(.19,.44);
    float height=smoothstep(1.2,7.1,p.z);
    float variation=noiseAt(p.xy*.104);
    float clump=noiseAt(tuft*2.18);
    float detail=1.-smoothstep(.035,.18,length(fwidth(tuft)));
    vec3 leaf=mix(vec3(.046,.111,.026),vec3(.145,.186,.029),variation);
    float branch=1.+.36*(clump-.5)+.46*(noiseAt(tuft*8.5)-.5)*detail;
    return mix(leaf,clamp(color,.006,.28),.21)*branch*(.54+.58*height);
  }
  vec3 n = normalize(planeNormal);
  if (atlas.x<871. && atlas.y>3075. && atlas.y<3555.)
    return entrance(atlas-vec2(3.5,3075.5),color,p,n);
  // Project along the measured endpoints, not a screen-space texture.
  vec2 bridge = mat2(1.,.0035,-.0035,1.)*(p.xy-vec2(-209.328,45.167));
  if (abs(bridge.x)<4.01 && bridge.y<.01 && bridge.y> -179.09
      && p.z>1.64 && p.z<3.76 && abs(n.z)>.97 && atlas.y<3072.) {
    vec3 stone = mix(vec3(.49,.423,.328),vec3(.27,.249,.193),smoothstep(3.2,3.24,abs(bridge.x)));
    return masonry(mix(stone,color,.13),bridge,vec2(.89,.435),-.43);
  }
  // Tone matching for repeated bays and eave contact. Leave the surveyed
  // orthophoto roof silhouettes, doorways and signs in place.
  if (bay.z>21.5 || (p.z>3. && abs(n.z)>.72 && atlas.y<3072. && atlas.x<3072.)) {
    // On a hip the seam runs down the slope, not across an entire U-shaped
    // building. Derive its direction from the plane of each roof facet.
    vec2 along=abs(n.z)>.9995 ? vec2(.9999,.015) : normalize(vec2(-n.y,n.x));
    vec2 roof=vec2(dot(along,p.xy),dot(vec2(-along.y,along.x),p.xy));
    // Use the fixed plane normal for both directions of travel. Screen
    // derivatives only decide when the joints are too fine to display.
    float aa=max(.002,.53*length(fwidth(p.xy)));
    float fade=1.-smoothstep(.09,.38,aa);
    vec3 baked=clamp(color,vec3(.035),vec3(.535));
    bool lantern=length(p.xy-vec2(-35.,39.))<33.;
    if(lantern) return masonry(mix(vec3(.358,.157,.092),baked,.19),roof,vec2(.53,.275),-.31);
    // The ortho can include a displaced outline from the next roof.
    // Retain the colour cue without projecting a second eave onto this one.
    vec3 finish=mix(vec3(.204,.186,.161),baked,.12);
    finish*=.96+.067*noiseAt(roof*.65)+fade*.04*(noiseAt(roof*13.)-.5);
    if(abs(n.z)>.9995)
      return masonry(finish,roof,vec2(1.19,.61),-.292);
    float seam=(fract(roof.x/.44+.5)-.5)*.44;
    float cap=joint(seam,.017,aa);
    float lip=joint(seam-.026,.009,aa);
    return finish*(1.+fade*(.33*cap-.41*lip));
  }
  if (abs(n.z)<.15) color *= .69+.31*smoothstep(0.,1.25,p.z);
  vec2 tangent=vec2(-planeNormal.y,planeNormal.x);
  vec2 wall=vec2(dot(p.xy,tangent/max(.001,length(tangent))),p.z);
  // Physical seat gaps remain visible from either end of the aisle.
  if (atlas.x>1717. && atlas.x<1735. && atlas.y>3414. && atlas.y<3432.) {
    float wear = noiseAt(vec2(p.y*.93,p.x*.79));
    float rise = smoothstep(3416.,3428.,atlas.y);
    vec3 seat = mix(vec3(.58,.069,.019),vec3(.902,.172,.033),.67*rise+.33*wear);
    return seat*(.91+.115*noiseAt(p.xy*.23));
  }
  if (atlas.x>1705. && atlas.x<1723. && atlas.y>3480. && atlas.y<3498.) {
    float band = abs(fract((p.y-261.)/3.48+.5)-.5);
    return mix(vec3(.059,.049,.043),vec3(.703,.578,.379),smoothstep(.006,.026,band));
  }
  // Use the actual opening coordinates instead of classifying JPEG colours.
  // Sills, reveals, seals and rails share a perspective-correct metric plane.
  if (bay.z>20.5) return color;
  if (bay.z>19.5) {
    // Small pediments meet their own inclined roof. Keep the photographed
    // stone face and use world-scale joints instead of a stretched picture.
    return masonry(mix(vec3(.562,.443,.307),color,.45),wall,vec2(.72,.33),-.24);
  }
  if (bay.z>18.5)
    return masonry(vec3(.338,.109,.062),abs(n.z)>.9?p.xy:wall,vec2(.24,.12),.30);
  if (bay.z>17.5) return masonry(vec3(.253,.104,.067),wall,vec2(.246,.082),.33);
  if (bay.z>16.5) {
    // Clay roof in a local frame on the slope, including the back of each gable.
    vec2 axis=vec2(-n.y,n.x)/max(.001,length(n.xy));
    vec2 roof=vec2(dot(p.xy,axis),dot(p.xy,vec2(-axis.y,axis.x))*abs(n.z)+p.z*length(n.xy));
    if (abs(n.z)>.999) roof=p.xy;
    float width=max(.001,.55*length(fwidth(roof)));
    float row=(fract(roof.y/.305+.5)-.5)*.305;
    float curve=cos(roof.x*25.75)*(1.-smoothstep(.042,.15,width));
    vec3 tile=vec3(.36,.114,.069)*(.9+.17*noiseAt(roof*.57));
    float relief=.123*curve-.28*joint(row,.012,width)+.136*joint(row-.024,.01,width);
    return tile*(1.+relief*(1.-smoothstep(.075,.22,width)));
  }
  if (bay.z>15.5) {
    // Recessed staggered brick ventilation screen in the two sports halls.
    vec2 aa=max(vec2(.001),.53*fwidth(wall));
    vec2 cell=wall/vec2(.25,.116);
    cell.x+=.5*mod(floor(cell.y),2.);
    vec2 hole=vec2(.067,.036)-abs(fract(cell)-.5)*vec2(.25,.116);
    vec2 opening=smoothstep(-aa,aa,hole);
    vec3 brick=masonry(vec3(.287,.098,.048),wall,vec2(.25,.116),.31);
    float vent=mix(.33,opening.x*opening.y,1.-smoothstep(.035,.091,max(aa.x,aa.y)));
    return mix(brick,vec3(.029,.019,.017),vent*.92);
  }
  if (bay.z>11.5) {
    // Store windows, lobby doors and arch heads have separate glazing.
    // A display bay must not acquire a handle at every mullion.
    vec2 uv=bay.xy;
    bool arch=bay.z<13.5, portal=bay.z<12.5, lobby=bay.z>14.5;
    vec2 aa=max(vec2(.00025),.54*fwidth(uv));
    float spring=portal?.51:.66;
    float halfWidth=portal?.32:arch?.41:.46;
    float x=uv.x-.5;
    vec2 archUV=vec2(x/halfWidth,max(uv.y-spring,0.)/(.93-spring));
    float opening=arch ? (1.-length(archUV))*halfWidth : min(halfWidth-abs(x),.935-uv.y);
    opening=min(opening,uv.y-(portal||lobby?.016:arch?.125:.085));
    float bevel=max(.0002,.55*fwidth(opening));
    float rim=joint(opening+.022,.031,bevel);
    vec3 finish=portal ? masonry(vec3(.301,.112,.073),wall,vec2(.246,.082),.29)
                       : masonry(vec3(.552,.46,.342),wall,vec2(.76,.37),-.29);
    finish=mix(finish,vec3(.695,.599,.466),rim);
    vec3 eye=normalize(vec3(cameraPosition.x,-cameraPosition.z,cameraPosition.y)-p);
    vec3 ray=reflect(-eye,n);
    float canopy=noiseAt(vec2(dot(ray.xy,tangent),ray.z)*8.+wall*.21);
    float high=smoothstep(-.13,.28,ray.z+.32*(canopy-.5));
    vec3 glass=mix(vec3(.036,.053,.062),vec3(.16,.24,.315),high);
    float glancing=pow(1.-min(abs(dot(n,eye)),1.),3.);
    float reveal=smoothstep(0.,.12,opening);
    float room=bay.w;
    vec2 inside=uv-vec2(dot(eye.xy,tangent),eye.z)*.142/max(.32,abs(dot(n,eye)));
    float blind=smoothstep(.65,.69,inside.y+room*.19)*step(.57,room);
    vec3 shop=mix(vec3(.042,.032,.026),vec3(.247,.184,.115),room);
    if(!arch && !lobby) {
      // Vary the depth and roller shade of each display. The light strip
      // is behind the glass. It must move with parallax, unlike the rails.
      vec2 width=max(aa,.55*fwidth(inside));
      float drop=.51+.35*fract(room*13.);
      float roller=step(.56,room)*smoothstep(drop-width.y,drop+width.y,inside.y);
      float slats=cos(inside.y*132.)*(1.-smoothstep(.006,.021,width.y));
      vec3 shade=vec3(.29,.255,.217)*(.94+.06*slats);
      float strip=joint(inside.y-.805,.012,width.y)*smoothstep(.03,.19,min(inside.x,1.-inside.x));
      shop+=vec3(.56,.448,.296)*strip*step(.31,room);
      shop=mix(shop,shade,roller);
      glass=mix(glass,shop,(.25+.23*blind+.18*roller+.15*noiseAt(inside*vec2(9.,4.)))*(1.-glancing));
    }
    glass=glass*(.61+.34*reveal)+vec3(.175,.192,.197)*glancing;
    float bar=max(joint(x,.009,aa.x),joint(uv.y-spring,.009,aa.y));
    if(!portal) bar=max(bar,joint(abs(x)-.237,.007,aa.x));
    if(arch && uv.y>spring){
      float radial=abs(abs(x)-.83*(uv.y-spring));
      bar=max(bar,joint(radial,.008,aa.x+aa.y));
    }
    glass=mix(glass,vec3(.037,.033,.03),bar);
    if(lobby || portal){
      float grip=joint(abs(x)-.041,.006,aa.x)*joint(uv.y-(portal?.161:.286),portal?.058:.104,aa.y);
      glass=mix(glass,vec3(.61,.417,.185),grip);
    }
    return mix(finish,glass,smoothstep(.012-bevel,.012+bevel,opening));
  }
  if (bay.z>10.5) {
    vec2 stone=vec2(dot(p.xy+vec2(.67802,.54141),tangent)+5.06,p.z);
    return masonry(vec3(.646,.582,.451)*(.82+.18*smoothstep(0.,1.,p.z)),stone,
                   vec2(10.12/12.,.405),-.29);
  }
  bool door=bay.z>9.5;
  if ((bay.z>.5 && bay.z<3.5) || door) {
    vec2 uv=bay.xy;
    vec2 aa=max(vec2(.0004),.55*fwidth(uv));
    bool staircase=bay.z>1.5 && bay.z<2.5;
    bool classroom=bay.z>2.5 && !door;
    vec2 margin=staircase ? vec2(.102,.065) : vec2(.067,.104);
    if (door) margin=vec2(.054,.079);
    float bottom=door ? .027 : classroom ? .206 : staircase ? .068 : .122;
    vec2 d=vec2(min(uv.x,1.-uv.x)-margin.x, min(uv.y-bottom,1.-uv.y-margin.y));
    vec2 glassArea=smoothstep(-aa,aa,d);
    vec2 trim=smoothstep(-aa,aa,d+vec2(.044,.056));
    vec2 rubber=smoothstep(-aa,aa,d+.013);
    float room=bay.w;
    vec3 eye=normalize(vec3(cameraPosition.x,-cameraPosition.z,cameraPosition.y)-p);
    float slant=pow(1.-min(1.,abs(dot(n,eye))),3.);
    vec3 ray=reflect(-eye,n);
    float sky=smoothstep(-.18,.26,ray.z);
    // A distant horizon and sky in the same ENU sun direction as the lake.
    // Keep highlights tied to the eye while curtains stay on their own floor.
    vec2 horizon=vec2(dot(tangent,ray.xy)*24.,ray.z*24.)+.22*wall;
    float canopy=noiseAt(horizon*.61)+.27*noiseAt(horizon*2.6);
    float skyline=smoothstep(.27,.87,canopy-1.86*ray.z);
    vec3 glass=mix(vec3(.043,.072,.061),vec3(.156,.242,.32),sky);
    glass=mix(glass,vec3(.029,.058,.048),.51*skyline);
    glass*=.63+.45*room;
    glass+=vec3(.17,.155,.132)*pow(max(0.,dot(ray,normalize(vec3(31.,-26.,70.)))),38.);
    // Recess the shades behind the pane. The mullions remain attached
    // to the frame while the view through the opening changes with the eye.
    vec2 inner = uv - vec2(dot(eye.xy,tangent),eye.z)*vec2(.086,.056)
      /max(.29,abs(dot(eye,n)));
    vec2 innerAA=max(aa,.55*fwidth(inner));
    float high = .48+.39*fract(room*17.3);
    float blind=step(.69,room)*smoothstep(high-innerAA.y,high+innerAA.y,inner.y);
    float slats=cos(inner.y*112.)*(1.-smoothstep(.007,.026,innerAA.y));
    float draw=.178+.204*fract(room*39.);
    float fold=abs(inner.x-.5+.058*sin(room*42.));
    float curtain=step(room,.36)*smoothstep(draw-innerAA.x,draw+innerAA.x,fold);
    float weave=.8+.2*cos(inner.x*83.)*(1.-smoothstep(.012,.037,innerAA.x));
    float recess=smoothstep(.008,.126,min(min(uv.x,1.-uv.x),1.-uv.y));
    if (!staircase && !door) {
      vec3 fabric=mix(vec3(.228,.228,.205),vec3(.345,.305,.239),fract(room*9.3));
      glass=mix(glass,fabric,max(blind*(.52+.062*slats),curtain*weave*.68)*(1.-slant));
    }
    glass+=vec3(.166,.201,.215)*slant;
    glass*=.65+.35*recess;
    float vertical=abs(uv.x-.5);
    float horizontal=abs(uv.y-(staircase ? .50 : .723));
    if (door) {
      // Keep the pair of leaves closed. Transom and sidelights follow
      // the opening, with reflections determined by the street facing it.
      horizontal=abs(uv.y-.69);
      float returnBar=abs(vertical-.327);
      vertical=mix(vertical,min(vertical,returnBar),step(.52,room));
      float satin=joint(uv.y-.37,.021,aa.y);
      glass=mix(glass,vec3(.405,.39,.322),.33*satin);
    }
    if (classroom) vertical=abs(abs(uv.x-.5)-.147);
    vec3 frame=staircase?vec3(.156,.159,.155):vec3(.416,.369,.30);
    if (door) frame=mix(vec3(.095,.074,.061),vec3(.277,.28,.241),room);
    vec3 seal=vec3(.036,.032,.027);
    float bars=max(joint(vertical,.021,aa.x),joint(horizontal,.012,aa.y));
    float metal=max(joint(vertical,.014,aa.x),joint(horizontal,.006,aa.y));
    glass=mix(mix(glass,seal,bars),frame*.72,metal);
    if (door) {
      float grip=joint(abs(uv.x-.5)-.048,.007,aa.x)*joint(uv.y-.29,.112,aa.y);
      glass=mix(glass,mix(vec3(.67,.46,.23),vec3(.68,.67,.61),room),grip);
    }
    float rim=joint(d.y+.036,.014,aa.y)*step(uv.y,.5);
    float bevel=joint(d.x+.037,.004,aa.x)+joint(d.y+.05,.005,aa.y);
    // Continue the surrounding ashlar or brick courses up to the actual reveal.
    float finish=bay.z<1.5 ? 5.+4.*(bay.z-1.) : (staircase ? 6. : 4.);
    // The ribbon lights over the two shopping rows sit in a stone surround.
    if (classroom && p.x>4. && p.x<82. && p.y> -44. && p.y< -5.) finish=6.;
    vec3 apron=wallFinish(wall,finish);
    vec3 surround=mix(apron,frame*(.92+.47*rim+.24*bevel),trim.x*trim.y);
    surround=mix(surround,seal,rubber.x*rubber.y);
    float shade=.67+.33*smoothstep(.00,.09,min(uv.x,1.-uv.y));
    shade*=1.-.21*(1.-smoothstep(.00,.033,-d.y-.056))*step(d.y,-.056)*step(uv.y,.45);
    return mix(surround,glass,glassArea.x*glassArea.y)*shade;
  }
  if (bay.z>3.5 && bay.z<6.5) return wallFinish(wall,bay.z);
  if (bay.z>8.5) {
    vec2 edge=min(bay.xy,1.-bay.xy);
    vec2 aa=clamp(fwidth(bay.xy)*.55,vec2(.001),vec2(.23));
    vec2 frame=smoothstep(vec2(.036)-aa,vec2(.036)+aa,edge);
    // One reflected skyline across the entire curtain wall, including stacked panels.
    vec3 eye=normalize(vec3(cameraPosition.x,-cameraPosition.z,cameraPosition.y)-p);
    vec3 ray=reflect(-eye,n);
    vec2 horizon=vec2(dot(tangent,ray.xy),ray.z)*9.+wall*.17;
    float sky=smoothstep(-.18,.29,ray.z+.16*(noiseAt(horizon)-.5));
    vec3 light=mix(vec3(.036,.071,.082),vec3(.168,.265,.349),sky)*(.92+.12*bay.w);
    light*=.78+.22*smoothstep(.00,.18,edge.y);
    light+=vec3(.104,.137,.165)*pow(1.-min(1.,abs(dot(eye,n))),3.);
    return mix(vec3(.037,.028,.026),light,frame.x*frame.y);
  }
  if (bay.z>7.5) {
    // Only the seven side elevations. The rectified entrance has its own UVs.
    float floorId=step(4.61,p.z)+step(9.01,p.z);
    float z=p.z-4.5*floorId;
    float span=bay.y;
    float x=(bay.x-.5)*span;
    float aa=max(.0006,.55*max(fwidth(bay.x)*span,fwidth(p.z)));
    bool middle=floorId==1.;
    float halfWidth=(middle?.277:.313)*span;
    float crown=middle ? 3.15 : 3.84;
    float height=middle ? 3.00 : 3.72;
    float sill=floorId==0. ? .28 : .78;
    float jamb=halfWidth-abs(x);
    float arch=halfWidth-length(vec2(x,max(z-crown,0.)));
    float opening=min(z-sill,middle?arch:min(jamb,crown-z));
    float border=min(min(z-sill,height-z),jamb);
    vec3 stone=masonry(vec3(.562,.473,.345)*(.95+.09*noiseAt(wall*1.7)),
      wall,vec2(.842,.368),-.31);
    float inlay=smoothstep(-.153-aa,-.153+aa,opening);
    float trim=joint(opening+.128,.014,aa);
    float segment=abs(fract(atan(x,max(.001,z-crown))*13./3.14159+.5)-.5);
    float join=step(crown,z)*step(.5,floorId)*step(floorId,1.5)*
      (1.-smoothstep(.006,.021+aa*4.,segment));
    vec3 band=vec3(.632,.554,.421)*(.96+.21*trim-.26*join);
    stone=mix(stone,band,inlay);
    stone*=1.-.36*smoothstep(-aa,aa,opening)*(1.-smoothstep(.012,.119,opening));
    vec3 eye=normalize(vec3(cameraPosition.x,-cameraPosition.z,cameraPosition.y)-p);
    vec3 ray=reflect(-eye,n);
    vec2 horizon=vec2(dot(tangent,ray.xy),ray.z)*14.+wall*.32;
    float sky=smoothstep(-.32,.23,ray.z+.23*noiseAt(horizon));
    float room=fract(bay.w+floorId*.417);
    vec3 glass=mix(vec3(.038,.062,.056),vec3(.186,.29,.34),sky)*(.57+.41*room);
    glass+=vec3(.073,.093,.111)*pow(1.-min(1.,abs(dot(eye,n))),2.);
    float rail=abs(fract((z-sill)/((height-sill)*.25)+.5)-.5)*(height-sill)*.25;
    float frame=max(max(joint(x,.034,aa),joint(rail,.025,aa)),joint(border,.061,aa));
    if(sunlightDirection.y<.08 && room>.42+.13*sin(room*40.+seconds*.01))
      glass+=vec3(4.1,2.55,1.15)*(1.-smoothstep(-.15,.08,sunlightDirection.y));
    vec3 window=mix(glass,vec3(.053,.031,.019),frame);
    float ledge=joint(z-sill+.092,.046,aa)*smoothstep(-.232,-.19,jamb);
    return mix(stone,window,smoothstep(-aa,aa,border))+ledge*vec3(.108,.099,.079);
  }
  if (bay.z>6.5) return vec3(.558,.483,.388)*(.96+.05*noiseAt(wall*2.));
  if (atlas.x>5676. && atlas.x<6062. && atlas.y>3486. && atlas.y<3872.) {
    float band=abs(fract((wall.x+1.5)/19.)-.5);
    float plinth=1.-smoothstep(3.65,3.72,p.z);
    float corner=smoothstep(.425,.455,band);
    float banding = 1.-smoothstep(.055,.095,abs(p.z-16.3));
    vec3 brick=mix(vec3(.323,.142,.084),vec3(.47,.292,.203),.87*corner);
    brick=mix(brick,vec3(.559,.478,.353),max(banding,.8*plinth));
    return masonry(brick,wall,vec2(.246,.082),.37);
  }
  if (atlas.x>386. && atlas.x<607. && atlas.y>3754. && atlas.y<4025.) {
    // Correct the photographed corner on repeated residential side walls.
    // Recesses and dormitory bays are approximations above the lower plinth.
    float tall = (4024.-atlas.y)/269.;
    float across = (atlas.x-387.)/219.;
    vec2 cells = vec2(across*5.,tall*6.);
    vec2 uv = fract(cells);
    float band = smoothstep(.035,.052,abs(uv.y-.1));
    vec3 stone = masonry(vec3(.34,.196,.131)*(.74+.26*band),wall,vec2(.247,.083),.29);
    vec2 reveal = vec2(.302,.314)-abs(uv-vec2(.5,.527));
    float gap = min(reveal.x,reveal.y);
    float aa = clamp(max(fwidth(cells.x),fwidth(cells.y))*.55,.006,.06);
    float rim = smoothstep(.016-aa,.016+aa,min(gap,abs(uv.x-.5)));
    vec3 glass = vec3(.076,.119,.149)*(.5+.6*uv.y+.27*grain(floor(cells)));
    vec3 room = mix(vec3(.032,.033,.037),glass,rim);
    vec3 face = mix(stone,room,smoothstep(-aa,aa,gap));
    return mix(color,face,.94*smoothstep(0.,.05,tall));
  }
  if (atlas.x>3163. && atlas.x<3304. && atlas.y>3075. && atlas.y<3353.) {
    float u = fract((atlas.x - 3163.5)/140.*3.);
    float z = (3352.5-atlas.y)/277.;
    bool base = z < .284;
    float start = base ? 0. : (z<.50 ? .284 : (z<.735 ? .5 : .735));
    float end = base ? .284 : (z<.50 ? .5 : (z<.735 ? .735 : 1.));
    float side = base ? .305 : .195;
    vec2 pane = vec2((u-side)/(1.-2.*side), (z-start-.035)/(end-start-.087));
    if (all(greaterThanEqual(pane,vec2(0.))) && all(lessThanEqual(pane,vec2(1.)))) {
      float bar = min(abs(pane.x-.5),abs(pane.y-.69));
      float border = min(min(pane.x,1.-pane.x),min(pane.y,1.-pane.y));
      float frame = smoothstep(.009,.019,bar)*smoothstep(.014,.033,border);
      vec3 glass = mix(color, vec3(.074,.147,.177) * (.56 + .66*pane.y),.56);
      vec2 bay = floor(vec2(wall.x/3.7,p.z/4.));
      glass *= .78+.34*grain(bay);
      glass += vec3(.048,.06,.082)*smoothstep(.58,.94,pane.y);
      return mix(vec3(.026,.036,.039), glass,frame);
    }
    if (!base) return masonry(mix(color,vec3(.314,.123,.079),.52),wall,vec2(.255,.083),.32);
    return masonry(mix(color,vec3(.62,.534,.415),.41),wall,vec2(.8,.37),-.26);
  }
  if (abs(n.z)<.15 && p.z<23. && color.r>color.g*1.18 && color.r>.1)
    return masonry(color,wall,vec2(.25,.086),.25);
  if (abs(n.z)<.1 && p.z<24. && color.r>color.b*1.1 && color.r>.24)
    return masonry(color,wall,vec2(.66,.33),-.095);
  return color;
}`;

function foliage(tile: T.Mesh, material: T.ShaderMaterial, distant: boolean) {
  const { index, attributes: { position, uv } } = tile.geometry;
  if (!index || !uv || !position) return;
  const centers: number[] = [];
  const a = new T.Vector3(), ab = new T.Vector3(), ac = new T.Vector3(), normal = new T.Vector3();
  let seed = distant ? 125 : 973;
  const random = () => ((seed = Math.imul(seed, 1664525) + 1013904223 >>> 0) / 4294967296);
  for (let i=0; i<index.count; i+=3) {
    const j = index.getX(i);
    const u = uv.getX(j)*6144, v = uv.getY(j)*4096;
    if (u < 1049 || u > 1134 || v < 3621 || v > 3689) continue;
    a.fromBufferAttribute(position,j);
    ab.fromBufferAttribute(position,index.getX(i+1)).sub(a);
    ac.fromBufferAttribute(position,index.getX(i+2)).sub(a);
    const area = normal.crossVectors(ab,ac).length()*.5;
    const count = Math.floor(area * (distant ? 1.35 : 18) + random());
    for (let k=0;k<count;k++) {
      const x = Math.sqrt(random()), y = x * random();
      centers.push(a.x+ab.x*(x-y)+ac.x*y, a.y+ab.y*(x-y)+ac.y*y, a.z+ab.z*(x-y)+ac.z*y, random()+(distant ? 2 : 0));
    }
  }
  if (!centers.length) return;
  const geometry = new T.InstancedBufferGeometry();
  geometry.setAttribute("position", new T.Float32BufferAttribute([-1,-1,0,1,-1,0,1,1,0,-1,1,0],3));
  geometry.setIndex([0,1,2,0,2,3]);
  geometry.setAttribute("leaf", new T.InstancedBufferAttribute(new Float32Array(centers),4));
  geometry.instanceCount = centers.length/4;
  geometry.boundingSphere = tile.geometry.boundingBox!.getBoundingSphere(new T.Sphere());
  geometry.boundingSphere.radius += distant ? 1.15 : .5;
  const leaves = new T.Mesh(geometry,material);
  leaves.raycast = () => {};
  tile.add(leaves);
  return leaves;
}

// Render the visible shore from the reflected camera. The target is sampled
// only by water, and is unbound while the reflection pass writes to it.
export function lakeCamera(camera: T.PerspectiveCamera, reflected: T.PerspectiveCamera) {
  const direction = camera.getWorldDirection(new T.Vector3());
  reflected.copy(camera, false);
  reflected.position.y = -.052 - camera.position.y;
  reflected.up.set(0, 1, 0).applyQuaternion(camera.quaternion);
  reflected.up.y *= -1;
  direction.y *= -1;
  reflected.lookAt(direction.add(reflected.position));
  reflected.updateMatrixWorld(true);
}

function mirror(shore: T.Box3[], owner: T.Material) {
  const plane = new T.PerspectiveCamera();
  const clip = new T.Matrix4();
  const frustum = new T.Frustum();
  const uniforms = {
    reflectionMap: {value: null as T.Texture | null},
    reflecting: {value:false}, mirrored:{value:false},
    reflectionClip: {value: new T.Matrix4()},
  };
  let target: T.WebGLRenderTarget | undefined;
  let drawn = -Infinity;
  const eye = new T.Vector3(), direction = new T.Quaternion();
  let canvas: HTMLCanvasElement | undefined;
  function release() {
    canvas?.removeEventListener("webglcontextlost",release);
    target?.dispose();
    target = undefined;
    uniforms.reflectionMap.value = null;
    uniforms.mirrored.value = false;
    drawn = -Infinity;
  }
  owner.addEventListener("dispose",release);
  function draw(renderer: T.WebGLRenderer, scene: T.Scene, camera: T.PerspectiveCamera) {
    camera.updateMatrixWorld();
    clip.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
    frustum.setFromProjectionMatrix(clip);
    const visible = camera.position.y >= .03 && shore.some(box => frustum.intersectsBox(box));
    if (!visible && (target || !shore.length)) {
      uniforms.mirrored.value = false;
      return;
    }
    // Compile the linear-colour pass with the first scene, before a turn
    // first brings the shore into the frustum. Never sample this warm-up.

    const time=performance.now();
    if (uniforms.mirrored.value && time-drawn < 64 &&
        eye.distanceToSquared(camera.position)<.012 && direction.angleTo(camera.quaternion)<.012) return;
    if (!target) {
      target = new T.WebGLRenderTarget(640,360,{samples:2});
      canvas = renderer.domElement;
      canvas.addEventListener("webglcontextlost",release);
    }
    lakeCamera(camera,plane);
    const previous=renderer.getRenderTarget(), shadows=renderer.shadowMap.autoUpdate;
    uniforms.reflectionMap.value = null;
    uniforms.reflecting.value = true;
    uniforms.mirrored.value = false;
    try {
      renderer.shadowMap.autoUpdate=false;
      renderer.setRenderTarget(target);
      renderer.render(scene,plane);
      uniforms.reflectionClip.value.multiplyMatrices(plane.projectionMatrix,plane.matrixWorldInverse);
      uniforms.mirrored.value = visible;
      eye.copy(camera.position);
      direction.copy(camera.quaternion);
      drawn = time;
    } finally {
      renderer.setRenderTarget(previous);
      renderer.shadowMap.autoUpdate=shadows;
      uniforms.reflecting.value = false;
      uniforms.reflectionMap.value=target.texture;
    }
  }
  return {draw, uniforms, hide: () => { uniforms.mirrored.value=false; }};
}

// The mesh exporter preserves UV corners, even when the two triangles of
// a window land in different tiles. Its 0–2 diagonal identifies the room.
export function openings(bounds: unknown) {
  const kinds = new Map([["stair",2],["transom",3],["academic",4],["college",5],
    ["limestone",6],["lintel",7],["reading",8],["hall-glass",9],["doors",10],["ashlar",11],
    ["portal",12],["arcade",13],["shop",14],["lobby",15],["screen",16],
    ["tiles",17],["plinth",18],["brick-paving",19],["gable",20],["steel",21],["roof",22],["clay",17]]);
  type Patch = {left:number; top:number; right:number; bottom:number; kind:number};
  const patches = new Map<number,Patch[]>();
  // Index the actual rectangles. After a coplanar cut even a valid stone
  // strip may have no corner at one of the four original atlas coordinates.
  const bin = (x:number, y:number) => Math.floor(x/128)+64*Math.floor(y/128);
  if (bounds && typeof bounds === "object") {
    for (const [name,r] of Object.entries(bounds)) {
      const kind = kinds.get(name) ?? (/^reading-\d+$/.test(name) ? 8 :
        // Encode the backing material (4/5/6) in exactly representable quarter steps.
        /^college-pane-\d+$/.test(name) ? 1 : /^academic-pane-\d+$/.test(name) ? .75 :
        /^limestone-pane-\d+$/.test(name) ? 1.25 : 0);
      if (!kind || !Array.isArray(r) || r.length!==4 || !r.every(Number.isFinite)) continue;
      const [left,top,right,bottom] = r;
      if (!(0<=left && left<right && right<6144 && 0<=top && top<bottom && bottom<4096)) continue;
      const patch = {left, top, right, bottom, kind};
      for (let y=Math.floor((top-.01)/128);y<=Math.floor((bottom+.01)/128);y++) {
        for (let x=Math.floor((left-.01)/128);x<=Math.floor((right+.01)/128);x++) {
          const key=x+64*y;
          let list=patches.get(key);
          if (!list) patches.set(key, list=[]);
          list.push(patch);
        }
      }
    }
  }
  return (geometry:T.BufferGeometry) => {
    const {index,attributes:{uv,position}} = geometry;
    const attr = new T.BufferAttribute(new Float32Array(position.count*4),4);
    if (!index || !uv || !patches.size) return attr;
    const patchAt = (i:number) => {
      const x=uv.getX(i)*6144, y=uv.getY(i)*4096;
      const list=patches.get(bin(x,y));
      if (list) for (const p of list)
        if (p.left-.01<=x && x<=p.right+.01 && p.top-.01<=y && y<=p.bottom+.01) return p;
    };
    const corner = (p:Patch,i:number) => {
      const u=(uv.getX(i)*6144-p.left)/(p.right-p.left);
      const v=(p.bottom-uv.getY(i)*4096)/(p.bottom-p.top);
      return {u:Math.round(u),v:Math.round(v),
        complete:Math.abs(u-Math.round(u))<.001 && Math.abs(v-Math.round(v))<.001};
    };
    for (let i=0; i<index.count; i+=3) {
      const a=index.getX(i), patch=patchAt(a);
      if (!patch) continue;
      const b=index.getX(i+1), c=index.getX(i+2), kind=patch.kind;
      if (patchAt(b)!==patch || patchAt(c)!==patch) continue;
      if ((kind>=4 && kind<=7) || kind===11 || kind>=16) {
        attr.setZ(a,kind); attr.setZ(b,kind); attr.setZ(c,kind);
        continue;
      }
      const x=corner(patch,a), y=corner(patch,b), z=corner(patch,c);
      if (!x.complete || !y.complete || !z.complete) continue;
      const lo = x.u+x.v===0 ? a : y.u+y.v===0 ? b : z.u+z.v===0 ? c : -1;
      const hi = x.u+x.v===2 ? a : y.u+y.v===2 ? b : z.u+z.v===2 ? c : -1;
      if (lo<0 || hi<0) continue;
      const seed = (position.getX(lo)+position.getX(hi))*.219
        +(position.getZ(lo)+position.getZ(hi))*.167+(position.getY(lo)+position.getY(hi))*.371;
      // Linear position modulo one creates visible diagonal stripes of
      // identical blinds. Hash the same diagonal on both triangles.
      const noise = Math.sin(seed*81.713)*43758.5453;
      const room = noise-Math.floor(noise);
      // The reading room uses world elevation for its three floors.
      // Store its metric width in the unused V channel. Both triangles
      // have the same diagonal, including when exported in separate tiles.
      if (kind === 8) {
        const span = Math.hypot(position.getX(hi)-position.getX(lo), position.getZ(hi)-position.getZ(lo));
        if (!(span > 0 && Number.isFinite(span))) continue;
        attr.setXYZW(a,x.u,span,kind,room);
        attr.setXYZW(b,y.u,span,kind,room);
        attr.setXYZW(c,z.u,span,kind,room);
      } else {
        attr.setXYZW(a,x.u,x.v,kind,room);
        attr.setXYZW(b,y.u,y.v,kind,room);
        attr.setXYZW(c,z.u,z.v,kind,room);
      }
    }
    return attr;
  };
}

export function finishCampus(tiles: T.Mesh[], map?: T.Texture) {
  const land = map ?? new T.DataTexture(new Uint8Array([0,0,0,255]),1,1);
  land.needsUpdate = true;
  const backdrop = sky();
  backdrop.material.addEventListener("dispose", () => land.dispose());
  if (tiles[0]?.parent) tiles[0].parent.add(backdrop);
  else { backdrop.material.dispose(); backdrop.geometry.dispose(); }
  const seconds = {value:0};
  const shore: T.Box3[] = [];
  const reflection = mirror(shore, backdrop.material);
  // Legacy meshes need a skirt. Current packages carry the same closed
  // plaza step in both the visual mesh and the collider.
  const edges = new Map<string, number[]>();
  for (const tile of land.userData.closedPlaza ? [] : tiles) {
    const { index, attributes: { position } } = tile.geometry;
    if (!index || tile.geometry.boundingBox!.distanceToPoint(new T.Vector3()) > 120) continue;
    for (let i=0;i<index.count;i+=3) {
      const ids = [index.getX(i),index.getX(i+1),index.getX(i+2)];
      if (ids.some(j => position.getY(j)!==0 || Math.abs(position.getZ(j))>90 || Math.abs(position.getX(j))>100)) continue;
      for (let k=0;k<3;k++) {
        const a = ids[k], b = ids[(k+1)%3];
        const x = position.getX(a), y = position.getZ(a), u = position.getX(b), v = position.getZ(b);
        const key = [x+","+y,u+","+v].sort().join("/");
        if (!edges.delete(key)) edges.set(key,[x,0,y,u,0,v,x,-.055,y,x,-.055,y,u,0,v,u,-.055,v]);
      }
    }
  }
  if (edges.size) {
    const border = new T.BufferGeometry();
    border.setAttribute("position",new T.Float32BufferAttribute([...edges.values()].flat(),3));
    border.computeVertexNormals();
    tiles[0].parent?.add(new T.Mesh(border,new T.MeshStandardMaterial({color:0x94846c,side:T.DoubleSide})));
  }
  const foliageWind = {value:1};
  const precipitation = {value:new T.Vector3()};
  let resolution = 2;
  const leaves = new T.ShaderMaterial({
    alphaToCoverage:true,
    uniforms:{seconds,foliageWind},
    vertexShader: `
      uniform float seconds;
      uniform float foliageWind;
      attribute vec4 leaf;
      varying vec2 local;
      varying vec3 tint;
      varying float leafSeed;
      void main() {
        leafSeed=fract(leaf.w);
        vec4 pos = modelViewMatrix * vec4(leaf.xyz,1.);
        float distanceToEye = length(pos.xyz);
        float noiseSeed=fract(leaf.w);
        float size=leaf.w>1. ?
          (.49+.39*noiseSeed)*smoothstep(24.,62.,distanceToEye)*(1.-smoothstep(174.,220.,distanceToEye)) :
          (.14+.19*noiseSeed)*(1.-smoothstep(35.,70.,distanceToEye));
        float breeze = sin(seconds*1.36+dot(leaf.xz,vec2(.85,.41))+.4*leaf.y);
        pos.x += foliageWind*.045*breeze*(.42+noiseSeed);
        pos.xyz += vec3(position.xy,.42)*size;
        gl_Position = projectionMatrix*pos;
        float angle = leaf.w*67.;
        local = mat2(cos(angle),sin(angle),-sin(angle),cos(angle)) * position.xy;
        tint = mix(vec3(.013,.027,.009),vec3(.175,.258,.057),
            (.15+.85*smoothstep(2.,8.,leaf.y))*(.14+.86*fract(angle)));
        tint.r *= 1.+.33*sin(leaf.x*.41+leaf.z*.34);
        tint.g *= .98+.12*cos(leaf.z*.29);
      }`,
    fragmentShader: `
      varying vec2 local;
      varying vec3 tint;
      varying float leafSeed;
      void main() {
        // A stem with three pairs of tapered, overlapping leaves. At
        // distance blend out the veins before the individual blades.
        vec2 q=local;
        float r=length(q);
        float pixel=clamp(length(fwidth(q))*.68,.003,.46);
        float fine=1.-smoothstep(.032,.103,pixel);
        float spread=.55+.21*sin(leafSeed*22.);
        float edge=.021-abs(q.x);
        edge=min(edge,.74-abs(q.y));
        float vein=0.;
        for(int i=0;i<3;i++) {
          float level=float(i);
          float side=sign(q.x);
          float offset=q.y+.54-.39*level-side*.047;
          float reach=spread*(1.-.094*level);
          float u=abs(q.x)/reach;
          float v=offset-u*(.28+.083*level);
          float width=.176*max(0.,4.*u*(1.-u));
          float blade=min(width-abs(v),min(u,1.-u)*reach);
          edge=max(edge,blade);
          vein=max(vein,(1.-smoothstep(.006,.018+pixel,abs(v)))*smoothstep(-pixel,pixel,blade));
        }
        float tip=(q.y-.23)*1.59;
        edge=max(edge,min(.158*4.*tip*(1.-tip)-abs(q.x),min(tip,1.-tip)*.63));
        float cluster=.667-r+.087*sin(12.*q.x+leafSeed)+.079*sin(16.*q.y);
        edge=mix(edge,cluster,smoothstep(.042,.157,pixel));
        float alpha=smoothstep(-pixel,pixel,edge);
        if(alpha<.24)discard;
        gl_FragColor=vec4(tint*(.83+.143*q.x+.14*q.y+.19*vein*fine),alpha);
        #include <colorspace_fragment>
      }`,
  });
  const nearby = new Map<T.Mesh, T.Mesh | undefined>();
  const distant = new Map<T.Mesh, T.Mesh | undefined>();
  const terrain: T.Mesh[] = [];
  const baseMaterials = new Map<T.MeshStandardMaterial,T.Material["onBeforeCompile"]>();
  const sun = daylight(terrain,backdrop.material);
  const facade = openings(land.userData.openings);
  for (const tile of tiles) {
    const material = tile.material;
    if (!(material instanceof T.MeshStandardMaterial)) continue;
    if (material.map?.image?.width !== 6144 || material.map.image.height !== 4096) continue;
    const p = tile.geometry.getAttribute("position");
    const water = new T.Box3();
    for (let j=0; j<p.count; j++) {
      if (Math.abs(p.getY(j)+.026)<.0002)
        water.expandByPoint(new T.Vector3(p.getX(j),p.getY(j),p.getZ(j)));
    }
    if (!water.isEmpty()) shore.push(water);
    tile.geometry.setAttribute("opening", facade(tile.geometry));
    if (!baseMaterials.has(material)) baseMaterials.set(material,material.onBeforeCompile);
    material.onBeforeCompile = shader => {
      Object.assign(shader.uniforms, reflection.uniforms, sun.uniforms);
      shader.uniforms.curbs = {value:land.userData.curbs === true};
      shader.uniforms.land = {value:land};
      shader.uniforms.seconds = seconds;
      shader.uniforms.precipitation = precipitation;
      shader.vertexShader = "attribute vec4 opening; varying vec4 bay; varying vec3 planeNormal; varying vec3 campusPos;\n" + shader.vertexShader.replace(
        "#include <begin_vertex>", "#include <begin_vertex>\nbay=opening; planeNormal=vec3(normal.x,-normal.z,normal.y); campusPos=vec3(position.x,-position.z,position.y);");
      // A seat base, jamb or internal return can meet the back of its
      // neighbour. Prefer its front face in the depth buffer without moving
      // the mesh or removing a wall visible from the other side.
      shader.vertexShader = shader.vertexShader.replace("#include <project_vertex>",
        `#include <project_vertex>
         if (dot(normalMatrix*normal,mvPosition.xyz)>0.)
           gl_Position.z+=min(3.6e-7*gl_Position.w,.00015);`);
      shader.fragmentShader = surfaces + "\n" + shader.fragmentShader
        .replace("#include <lights_fragment_begin>",sunlight)
        .replace("#include <map_fragment>",
        `#include <map_fragment>
         vec2 atlas=vMapUv*vec2(6144.,4096.);
         diffuseColor.rgb=detail(diffuseColor.rgb,atlas);
         // Only exposed upper faces collect snow and rain. Exclude the lake plane.
         float accumulation=smoothstep(.55,.96,planeNormal.z)*step(.001,abs(campusPos.z+.026));
         float wetFilm=precipitation.x*accumulation;
         float snowCover=precipitation.y*accumulation;
         diffuseColor.rgb*=1.-.28*wetFilm;
         diffuseColor.rgb=mix(diffuseColor.rgb,vec3(.79,.84,.91),snowCover*.76);
         vec2 drift=campusPos.xy*.018+vec2(seconds*.037,seconds*.011);
         float shade=.5+.25*sin(drift.x+.8*sin(drift.y))+.25*cos(drift.y*1.4);
         diffuseColor.rgb*=1.-precipitation.z*.18*shade;`)
        .replace("#include <roughnessmap_fragment>",
        `#include <roughnessmap_fragment>
         roughnessFactor=mix(roughnessFactor,.21,wetFilm);`);
    };
    terrain.push(tile);
  }
  // Keep dense foliage only around the active camera, including free flight.
  // Extra distance on unload prevents churn at tile boundaries.
  const last = new T.Vector3(Infinity, Infinity, Infinity);
  const update = (position: T.Vector3, time = 0, wind = 1, weather = "clear", quality = 2) => {
    if (basic) return;
    foliageWind.value = Math.min(3,Math.max(0,wind));
    seconds.value = time / 1000;
    precipitation.value.set(weather === "storm" ? 1 : weather === "rain" ? .72 : 0,
      weather === "snow" ? 1 : 0, weather === "cloud" ? 1 : weather === "clear" ? .18 : 0);
    if (quality === resolution && last.distanceToSquared(position) < 36) return;
    resolution = quality;
    last.copy(position);
    for (const tile of terrain) {
      const distance = tile.geometry.boundingBox!.distanceToPoint(position);
      for (const layer of [nearby, distant]) {
        const far = layer === distant;
        const limit = (far ? 226 : 76) * (quality < 2 ? .52 + .23 * quality : 1);
        if (distance < limit && !layer.has(tile)) layer.set(tile, foliage(tile,leaves,far));
        if (distance > limit+14 && layer.has(tile)) {
          const mesh = layer.get(tile);
          if (mesh) { tile.remove(mesh); mesh.geometry.dispose(); }
          layer.delete(tile);
        }
      }
    }
  };
  // A failed custom program must not leave the observer showing sky alone.
  // Restore the packaged textures. Geometry and the camera collider stay put.
  let basic = false;
  function fallback() {
    if (basic) return;
    basic = true;
    for (const [material, compile] of baseMaterials) {
      material.onBeforeCompile = compile;
      material.needsUpdate = true;
    }
    for (const layer of [nearby,distant]) {
      for (const [tile,mesh] of layer) {
        if (mesh) { tile.remove(mesh); mesh.geometry.dispose(); }
      }
      layer.clear();
    }
    sun.release();
    leaves.dispose();
  }
  return Object.assign(update, {reflect: reflection.draw, hideReflection:reflection.hide, light:sun.bake, fallback});
}
