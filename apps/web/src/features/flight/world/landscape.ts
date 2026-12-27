import * as T from "three";
import {anatomy,conifer,type Tree} from "./nature";
import {randomAt} from "./atlas";
import {radius as outlineRadius,shell} from "./appearance";
import {codebook,dense,network,scale} from "../models/infer";
import terrain from "../models/terrain.json";
import basins from "../models/basins.json";
import peaks from "../models/peaks.json";
import {sunlight,type Earth} from "./geography";

// The sun disc, direct light, distant shadows and the specular path across
// water must move together. Use a continuous orbit through noon and midnight.
export function solar(day:number,out:T.Vector3,earth?:Earth,season?:number,landform=false) {
  if(earth){
    const ray=sunlight(earth,day,season);
    return out.set(ray.east,ray.up,-ray.north);
  }
  const a=(day-6)*Math.PI/12;
  return out.set((landform?2.8:1)*.38*Math.cos(a),(landform?2.7:1)*Math.sin(a),-.89*Math.cos(a)**2-.11).normalize();
}

// The trunk splits above head height. Each limb tapers into a crown
// inside the upper cylinder also used for clearance checks.
export function fork(distant:boolean,tree?:Tree){
  const xyz:number[]=[],idx:number[]=[];
  const sides=distant?5:9;
  const limb=(x:number,z:number,y:number,r:number,dx:number,dz:number,end:number,tip:number)=>{
    const start=xyz.length/3;
    for(let k=0;k<sides;k++){
      const a=k*2*Math.PI/sides;
      const co=Math.cos(a),sn=Math.sin(a);
      xyz.push(x+r*co,y,z+r*sn,dx+tip*co,end,dz+tip*sn);
      const i=start+k*2,j=start+((k+1)%sides)*2;
      idx.push(i,i+1,j,j,i+1,j+1);
    }
    for(let k=1;k<sides-1;k++){
      const a=start+2*k;
      idx.push(start,a,a+2,start+1,a+3,a+1);
    }
  };
  limb(0,0,-.5,.08,.034,.015,.5,.027);
  for(let i=0;i<6;i++){
    const a=i*2.4,y=tree?(tree==="birch"?.13:-.042)+.048*i:-.44+.076*i;
    const x=.21*Math.cos(a),z=.21*Math.sin(a);
    limb(.01,0,y,.048,x,z,y+.26,.027);
    limb(x,z,y+.26,.027,1.93*x,1.93*z,.35+i*.028,.009);
    if(!distant) limb(x,z,y+.26,.02,1.3*x-z,1.3*z+x,.27+i*.035,.006);
  }
  const g=new T.BufferGeometry();
  g.setAttribute("position",new T.Float32BufferAttribute(xyz,3));
  g.setIndex(idx);g.computeVertexNormals();
  return g;
}

// Whorls of overlapping boughs join a single tapered trunk. The same coarse
// envelope is used for distant crowns, without disconnected foliage clusters.
export function spruce(far:boolean,compact:boolean) {
  const points:number[]=[],faces:number[]=[],random=randomAt(5577,1,0);
  const vertex=(a:number,r:number,h:number)=>{
    points.push(Math.cos(a)*r,Math.min(.5,h),Math.sin(a)*r);
    return points.length/3-1;
  };
  const count=compact?5:far?7:10,limbs=compact?7:far?9:12;
  for(let tier=0;tier<count;tier++){
    const t=tier/count,base=-.23+.73*t;
    const wide=.46*(1-t*.9);
    const top=vertex(0,0,base+.23*(1-t*.54)),root=vertex(0,0,base-.19*(1-t));
    const edges:number[]=[];
    for(let k=0;k<limbs*2;k++){
      const a=tier*1.417+Math.PI*(k+.24*random())/limbs;
      const tip=k%2===0,r=wide*(tip?.81+.18*random():.42+.28*random());
      const h=base-(tip?.155+.1*random():.042+.09*random())*(1-.72*t);
      edges.push(vertex(a,r,h));
    }
    for(let k=0;k<edges.length;k++){
      const b=edges[k],c=edges[(k+1)%edges.length];
      faces.push(top,c,b,root,b,c);
    }
  }
  const shape=new T.BufferGeometry();
  shape.setAttribute("position",new T.Float32BufferAttribute(points,3));
  shape.setIndex(faces);shape.computeVertexNormals();
  return shape;
}

// Each clump uses the same local frame at either LOD. Small branch tips and
// individual leaves disappear with distance, the silhouette stays in place.
export function canopy(pine:boolean,distant:boolean,compact=false,profile?:number[]){
  const xyz:number[]=[],idx:number[]=[];
  const random=randomAt(768,pine?1:0,0);
  const vertex=(x:number,y:number,z:number)=>{
    const k=Math.max(1,Math.hypot(x,z)/.466);
    xyz.push(x/k,Math.min(.5,Math.max(-.5,y)),z/k);
    return xyz.length/3-1;
  };
  if(compact && profile)return shell(profile,false,true);
  if(compact){
    // A continuous irregular envelope instead of dozens of overlapping
    // leaf clusters. Retain the trunk axis and the tree's original extent.
    const sides=7;
    const outline=pine?[.38,.23,.31,.16,.20,.086]:[.26,.38,.45,.43,.34,.2];
    const bottom=vertex(0,-.46,0),tip=vertex(.015,.5,.015);
    for(const [row,radius] of outline.entries()){
      const level=row/(outline.length-1);
      for(let k=0;k<sides;k++){
        const angle=(k+.21*(row%2))*Math.PI*2/sides;
        const r=radius*(.91+.16*random());
        const a=vertex(r*Math.cos(angle),-.378+.774*level+.045*random(),r*Math.sin(angle));
        const b=a-k+(k+1)%sides;
        if(!row) idx.push(bottom,a,b);
        else idx.push(a-sides,a,b-sides,b-sides,a,b);
        if(row===outline.length-1) idx.push(tip,b,a);
      }
    }
    const shell=new T.BufferGeometry();
    shell.setAttribute("position",new T.Float32BufferAttribute(xyz,3));
    shell.setIndex(idx);shell.computeVertexNormals();
    return shell;
  }
  const tuft=(x:number,y:number,z:number,r:number,h:number,phase:number)=>{
    const sides=distant?5:8;
    const top=vertex(x,y+h,z),base=vertex(x,y-h*.71,z);
    for(let i=0;i<sides;i++){
      const t=i*2*Math.PI/sides+phase;
      const d=r*(.91+.14*Math.sin(3*t+phase)+.06*Math.cos(5*t-phase));
      const cx=d*Math.cos(t),cz=d*Math.sin(t);
      const edge=y+h*.18*Math.sin(3*t);
      const a=vertex(x+cx,edge-h*.23,z+cz);
      const b=base+1+2*((i+1)%sides);
      const taper=pine?.53:.84;
      vertex(x+cx*taper,edge+h*.57,z+cz*taper);
      idx.push(top,b+1,a+1,base,a,b,a,a+1,b,b,a+1,b+1);
    }
  };
  const count=pine?18:15;
  const tips=randomAt(931,pine?1:0,0);
  for(let n=0;n<count;n++){
    const t=n*2.39996+random()*.52,level=n/count;
    const extent=profile?outlineRadius(profile,t,.11+level*.83):0;
    const radius=(profile?.63*extent:pine?.34*(1-level):.3*Math.sin((.11+level*.83)*Math.PI))*(.72+random()*.34);
    const x=Math.cos(t)*radius,z=Math.sin(t)*radius;
    const y=-.32+level*.67+random()*.036;
    const r=profile?.049+.34*extent:pine?.185-.112*level:.138+random()*.086;
    const h=pine?.158:.121+random()*.069;
    tuft(x,y,z,r,h,t);
    if(distant) continue;
    // Small sprays fan out from a shared stem. The two faces have separate
    // normals so a backlit crown still catches light from above.
    for(let j=0;j<7;j++){
      const u=t+tips()*4.5-2.25;
      const dx=Math.cos(u),dz=Math.sin(u);
      const q=y+(tips()-.5)*h,lean=(pine?-.05:.03)+tips()*.052;
      for(const l of [-1,0,1]){
        const length=r*(1.12+tips()*.34),width=.016+tips()*.018;
        const px=x+r*.88*dx,pz=z+r*.88*dz;
        const a=vertex(x+r*.54*dx,q,z+r*.54*dz);
        const b=vertex(px-width*dz,q+lean*.49+width,pz+width*dx);
        const c=vertex(px+width*dz,q+lean*.49-width,pz-width*dx);
        const tip=vertex(x+length*dx-l*.071*dz,q+lean+.027*l,z+length*dz+l*.071*dx);
        idx.push(a,b,c,b,tip,c);
        xyz.push(...xyz.slice(a*3,(tip+1)*3));
        idx.push(a+4,c+4,b+4,b+4,c+4,tip+4);
      }
    }
  }
  if(profile){
    // The closed crown follows the scan. Sprays only fill the outer fringe.
    const core=shell(profile,false,distant);
    const positions=core.getAttribute("position"),offset=xyz.length/3;
    for(let k=0;k<positions.count;k++)vertex(positions.getX(k)*.75,positions.getY(k),positions.getZ(k)*.75);
    const indices=core.getIndex()!;
    for(let k=0;k<indices.count;k++)idx.push(offset+indices.getX(k));
    core.dispose();
  }else tuft(0,-.025,0,pine?.15:.205,.456,.84);
  const mesh=new T.BufferGeometry();
  mesh.setAttribute("position",new T.Float32BufferAttribute(xyz,3));
  mesh.setIndex(idx);mesh.computeVertexNormals();
  return mesh;
}

// Beyond the collision window the terrain is scenery only. Sample a stationary
// world-space height field on a polar grid. Keep the foot of every slope below
// the ground plane and match its haze to the distant floor.
export function highlands(seed:number,relief:number,sky:Record<string,T.IUniform>,range=0,snow=0,dry=false){
  const pos:number[]=[],layers:number[]=[],faces:number[]=[];
  const slices=range?832:512,rows=range?36:22;
  for(let layer=0;layer<3;layer++){
    for(let j=0;j<=rows;j++){
      const start=pos.length/3;
      for(let k=0;k<slices;k++){
        const a=k*Math.PI*2/slices;
        pos.push(Math.cos(a),j/rows,Math.sin(a));layers.push(layer);
      }
      if(!j) continue;
      const base=start;
      for(let k=0;k<slices;k++){
        const a=base+k,b=base+(k+1)%slices;
        faces.push(a,b,a-slices,a-slices,b,b-slices);
      }
    }
  }
  const geometry=new T.BufferGeometry();
  geometry.setAttribute("position",new T.Float32BufferAttribute(pos,3));
  geometry.setAttribute("terrace",new T.Float32BufferAttribute(layers,1));
  geometry.setIndex(faces);
  const mat=new T.ShaderMaterial({
    side:T.DoubleSide,uniforms:{...sky,rangeHeight:{value:range},frost:{value:snow},dry:{value:Number(dry)},relief:{value:relief},shift:{value:(seed%16381)*.071}},
    vertexShader:`
      attribute float terrace;
      uniform float shift,relief,rangeHeight;
      varying vec3 spot,slopeNormal;
      varying float layer,ravine;
      float hash(vec2 q){
        vec3 t=fract(vec3(q.xyx)*vec3(.1031,.103,.0973));
        t+=dot(t,t.yzx+33.33);
        return fract((t.x+t.y)*t.z);
      }
      float hills(vec2 q){
        vec2 f=fract(q),p=floor(q);
        f=f*f*(3.-2.*f);
        return mix(mix(hash(p),hash(p+vec2(1.,0.)),f.x),
                   mix(hash(p+vec2(0.,1.)),hash(p+1.),f.x),f.y);
      }
      float reliefAt(vec2 q,out float valley){
        // Domain warp first, then split drainage channels at finer scales.
        // Both sides of a watershed share the same parent valley.
        vec2 flow=q+vec2(hills(q*.93),hills(q*.83+12.1))*.51;
        mat2 spin=mat2(.8,.6,-.6,.8);
        float divide=1.-length(vec2(2.*hills(flow*1.38)-1.,.09));
        vec2 branch=spin*flow*2.51+divide*.38;
        float trough=abs(hills(branch)-.47);
        valley=(1.-smoothstep(.0,.22,trough))*(1.-.53*divide);
        float spur=abs(2.*hills(spin*branch*1.86)-1.);
        float h=.18+.48*hills(q*.78)+.33*divide+.105*spur+.045*hills(branch*3.)-.12*valley;
        if(rangeHeight>0.){
          float teeth=abs(2.*hills(branch*4.52)-1.);
          float crest=1.-abs(2.*hills(spin*flow*.77)-1.);
          h=mix(h,h*(.53+.52*crest)+.074*teeth+.04*hills(flow*32.),rangeHeight);
        }
        return h;
      }
      void main(){
        layer=terrace;
        float v=position.y,width=126.+layer*47.;
        float radius=255.+step(.01,rangeHeight)*90.+layer*(155.+layer*61.)+width*v;
        vec2 point=cameraPosition.xz+radius*position.xz;
        float scale=103.+66.*layer;
        vec2 q=point/scale+shift;
        float height=reliefAt(q,ravine);
        float shape=max(0.,sin(3.14159265*v));
        float peak=(.117+.069*layer+.10*rangeHeight)*radius*mix(.38,1.,relief);
        spot=vec3(point.x,shape*peak*height-1.,point.y);
        // Interpolate terrain gradients across triangles. Screen-space face
        // normals made the entire ridge shimmer as the observer moved.
        float discardVal;
        vec2 grad=vec2(reliefAt(q+vec2(.032,0.),discardVal),
                       reliefAt(q+vec2(0.,.032),discardVal))-height;
        grad*=shape*peak/(.032*scale);
        grad+=position.xz*height*peak*3.14159265*cos(3.14159265*v)/width;
        slopeNormal=normalize(vec3(-grad.x,1.,-grad.y));
        gl_Position=projectionMatrix*viewMatrix*vec4(spot,1.);
      }`,
    fragmentShader:`
      uniform float day,cloud,relief,frost,dry,rangeHeight;
      uniform vec3 sun,low;
      varying vec3 spot,slopeNormal;
      varying float layer,ravine;
      void main(){
        vec3 n=normalize(slopeNormal);
        if(rangeHeight>0.){
          vec3 facet=normalize(cross(dFdx(spot),dFdy(spot)));
          n=normalize(mix(n,facet*sign(facet.y),.43));
        }
        float incidence=max(0.,dot(n,sun));
        float slope=1.-n.y;
        float sunward=pow(max(0.,dot(normalize(spot-cameraPosition),sun)),9.);
        float canopy=.5+.5*sin(spot.x*.48+sin(spot.z*1.31))*sin(spot.z*.75+sin(spot.x*.29));
        float bedding=spot.y*.92+.083*spot.x+sin(spot.z*.063);
        float strata=sin(bedding+rangeHeight*(2.4*ravine+3.2*canopy))*
          (1.-smoothstep(.44,1.85,fwidth(bedding)));
        vec3 base=mix(vec3(.024,.124,.079),vec3(.09,.182,.32),layer*.5);
        float bare=smoothstep(.17,.54,slope+.08*canopy+.11*ravine);
        vec3 stone=mix(base,mix(vec3(.27,.225,.18),vec3(.104,.166,.253),layer*.37)*(.96+.10*strata),bare);
        stone=mix(stone,vec3(.48,.18,.058)*(.91+.14*strata),dry);
        float ice=smoothstep(.59,.91,frost+.0015*spot.y-.81*slope+.14*canopy-.12*ravine);
        stone=mix(stone,vec3(.71,.79,.91),ice*frost);
        vec3 side=stone*(.55+.24*canopy+incidence*vec3(1.36,1.13,.78))*(1.-.36*ravine);
        side+=vec3(.36,.21,.093)*sunward;
        // Match fog at the foot of the hills. A dark distant wall behind
        // fully fogged trees makes the trees look like white silhouettes.
        float breeze=.5+.5*sin(spot.x*.019+spot.z*.023+ravine);
        float air=smoothstep(1.,22.+layer*24.+6.*breeze+rangeHeight*48.,spot.y);
        // Preserve cool shadow detail through the warm aerial perspective.
        float skylight=clamp(.25+.75*n.y,0.,1.);
        side+=vec3(.023,.052,.086)*skylight*(1.-incidence)*(.72+.28*canopy);
        float depth=.69-.14*layer;
        vec3 haze=mix(low,low*vec3(.58,.78,1.04),.59*air*(1.-cloud));
        vec3 color=mix(haze,day*side,air*depth*(1.-cloud*.94)*smoothstep(.055,.43,relief));
        if(rangeHeight>0.){
          float lit=smoothstep(.03,.65,incidence);
          float dusk=1.-smoothstep(.07,.5,sun.y);
          float chutes=sin(spot.z*.28+spot.y*.071+sin(spot.x*.061)*3.5);
          float scree=smoothstep(.21,.68,slope+.126*chutes+.19*ravine+.065*strata);
          vec3 glacier=mix(vec3(.65,.82,.99),vec3(.135,.16,.22),scree);
          vec3 stoneLit=mix(stone,glacier,frost);
          vec3 skyFill=mix(vec3(.18,.28,.52),vec3(.46,.54,.73),n.y);
          vec3 beam=mix(vec3(1.2,1.1,.9),vec3(2.1,.83,.28),dusk);
          vec3 face=stoneLit*(skyFill+beam*lit)*(.93+.052*strata-.26*ravine);
          vec3 vapor=mix(vec3(.39,.55,.78),low,.46+.25*sunward);
          color=mix(vapor*(.24+.76*day),face*(.14+.86*day),
            air*(.71-.095*layer)*(1.-cloud*.92));
        }
        gl_FragColor=vec4(color,1.);
        #include <colorspace_fragment>
      }`,
  });
  const mesh=new T.Mesh(geometry,mat);
  mesh.frustumCulled=false;
  return mesh;
}

// Wind-carved ridges, with a continuous skirt at ground level. Both grids
// sample one analytic surface inside the tile's original collision ellipse.
// The latent code selects a drainage pattern. Sample the same implicit
// surface at nested grid coordinates for each level of detail.
function reliefBank(label:[string,string],model:typeof terrain) {
  const decoder=network(label,model.layers,13+8,1,()=>codebook(model.codes,8) &&
    model.codes.length>1 && model.layers.length>1 &&
    model.layers.slice(0,-1).every(layer=>layer.length>1 && layer.length<=64));
  return {...model,decoder,cache:model.codes.map(()=>new Float32Array(24*64).fill(-1))};
}
const original=reliefBank(["地形","Terrain"],terrain);
const measured=reliefBank(["山体地貌","Mountain relief"],peaks);
const expanded=reliefBank(["侵蚀地形","Eroded terrain"],basins);
export const relief={terrain:original.decoder,peaks:measured.decoder,basins:expanded.decoder};
const input=new Float32Array(64),hidden=new Float32Array(64);
// Split the first affine transform into a shared angular/radial part and a
// per-basin code. Keep old world addresses on the original evaluation path.
const basis=new Array<Float64Array>(24*64);
const offsets=basins.codes.map(code=>Float64Array.from(basins.layers[0],row=>
  code.reduce((sum,c,i)=>sum+c*row[13+i],0)/(scale*scale)));
function eroded(bank:typeof original,variant:number,t:number,v:number,offset:number) {
  const id=Math.abs(variant)%bank.codes.length;
  const cache=bank.cache[id];
  if(cache[offset]>=0) return cache[offset];
  let x=input,y=hidden;
  let n=0,start=0;
  if(bank!==expanded || !basis[offset]){
    x[n++]=v*2-1;x[n++]=Math.sin(v*6);x[n++]=Math.cos(v*12);
    for(const m of [1,2,3,5,8]) {x[n++]=Math.cos(m*t);x[n++]=Math.sin(m*t);}
    if(bank===expanded)basis[offset]=Float64Array.from(bank.layers[0],row=>{
      let sum=row[21];
      for(let j=0;j<13;j++)sum+=row[j]*x[j];
      return sum/scale;
    });
    else for(const code of bank.codes[id]) x[n++]=code/scale;
  }
  if(bank===expanded){
    const base=basis[offset],code=offsets[id];
    n=base.length;
    for(let j=0;j<n;j++)x[j]=Math.tanh(base[j]+code[j]);
    start=1;
  }
  for(let k=start;k<bank.layers.length;k++){
    const layer=bank.layers[k];
    dense(layer,x,n,y,k===bank.layers.length-1);
    const temp=x;x=y;y=temp;n=layer.length;
  }
  return cache[offset]=Math.max(0,Math.min(1,x[0]));
}

// Decode away from the animation loop. Share the cache across worlds,
// yielding between rows so the Back button stays responsive.
export async function prepareRelief(signal:AbortSignal,spatial:boolean|"basins"=false) {
  const bank=spatial==="basins"?expanded:spatial?measured:original;
  let start=performance.now();
  for(let id=0;id<bank.codes.length;id++){
    for(let j=1;j<24;j++){
      signal.throwIfAborted();
      for(let k=0;k<64;k++) eroded(bank,id,k/32*Math.PI,j/24,j*64+k);
      if(performance.now()-start>9) {
        await new Promise(resolve=>setTimeout(resolve,0));
        start=performance.now();
      }
    }
  }
}

export function ridge(distant:boolean,variant=0,compact=false,closed=false,spatial:boolean|"basins"=false){
  const bank=spatial==="basins"?expanded:spatial?measured:original;
  const relief=bank.codes;
  const xyz:number[]=[],faces:number[]=[];
  const columns=compact?16:distant?32:64,rows=compact?6:distant?12:24;
  // World coordinates choose a continuous mixture of two drainage basins.
  // Evaluate both at identical anchors on the low and high detail grids.
  const phase=variant*2.399963;
  const secondary=(variant+1+Math.floor(variant/relief.length)%(relief.length-1))%relief.length;
  const weight=.14+.31*(.5+.5*Math.sin(phase*.73));
  const lean=.087*Math.sin(phase+1);
  const exposure=.5+.5*Math.cos(phase+1.5),beds=3+variant%5;
  const fissures=3+variant%4;
  const breadth=.5+.5*Math.sin(phase-.44);
  for(let j=0;j<rows;j++){
    const v=j/rows;
    for(let k=0;k<columns;k++){
      const t=k/columns*Math.PI*2;
      // An off-centre crest, an eroded saddle and strata. Use polar
      // coordinates for a watertight seam, independent of travel direction.
      const angle=t+phase;
      const fold=.52*Math.sin(3*angle+v)+.31*Math.sin(5*angle-2*v)+.17*Math.sin(9*angle);
      const along=Math.abs(Math.cos(angle));
      const shoulders=Math.sin(v*Math.PI);
      const path=angle+.12*fold+(.05+.09*exposure)*Math.sin(v*5+phase);
      const split=Math.abs(Math.sin(fissures*path+.37*Math.sin(7*angle+v)));
      const tributary=Math.abs(Math.sin(9*path+phase+split*.74-v*1.6));
      const gully=(1-split)**2*(.44+.56*(1-tributary))+.26*(1-tributary)**3;
      const r=(.452+.031*fold-.028*gully*shoulders)*(1-v)*(.99+v*(.21+.34*along));
      // Windward shelves broaden as the exposed slope retreats. Vary
      // the shape of the summit independently from its azimuth.
      const rise=v+.245*breadth*shoulders;
      const lip=.5-.5*Math.cos(rise*Math.PI);
      const shelf=(.009+.027*exposure)*Math.tanh(2.3*Math.sin(v*beds*5+phase+fold))*shoulders;
      const ridge=(along-.5)*(.43-.25*breadth)+.137*fold+.062*Math.cos(2*angle+v)
        +.11*exposure*Math.cos(angle+v*.75);
      const top=(.62+.15*Math.sin(phase+1)+.095*fold*shoulders);
      const strata=lip*top+shoulders*(ridge+.045-(.07+.096*exposure)*gully)+shelf;
      const sample=(j*24/rows)*64+k*64/columns;
      const erosion=j?(1-weight)*eroded(bank,variant,t,v,sample)+weight*eroded(bank,secondary,t,v,sample):0;
      const cap=Math.max(0,(v-.72)/.28);
      const h=.36*strata+.64*erosion;
      const riseToCrest=h+(1-h)*cap*cap*(3-2*cap);
      xyz.push(r*Math.cos(t)+lean*v,Math.max(0,Math.min(1,riseToCrest))-.5,r*Math.sin(t)-.06*v);
      const a=j*columns+k,b=j*columns+(k+1)%columns;
      if(j===rows-1) faces.push(a,rows*columns,b);
      else faces.push(a,a+columns,b,b,a+columns,b+columns);
    }
  }
  // Scale the full relief to the physical height, retaining a low saddle
  // between summits. A common profile peak keeps distant ridges recognizable.
  xyz.push(lean,.5,-.06);
  // Ground mountains disappear into the floor. Suspended outcrops can be
  // seen from underneath, so their base needs its own outward facing cap.
  if(closed){
    const centre=xyz.length/3;
    xyz.push(0,-.5,0);
    for(let k=0;k<columns;k++) faces.push(centre,k,(k+1)%columns);
  }
  let peak=.01;
  for(let i=1;i<xyz.length;i+=3) peak=Math.max(peak,xyz[i]+.5);
  for(let i=1;i<xyz.length;i+=3) xyz[i]=(xyz[i]+.5)/peak-.5;
  const mesh=new T.BufferGeometry();
  mesh.setAttribute("position",new T.Float32BufferAttribute(xyz,3));
  mesh.setIndex(faces);mesh.computeVertexNormals();
  return mesh;
}

// Pitched roof with a real ridge and two closed gables, not a rotated cone.
export function gable(){
  const points:number[]=[];
  const p=(x:number,y:number,z:number)=>points.push(x,y,z);
  for(const s of [-1,1]){
    p(s*.5,-.5,-s*.5);p(s*.5,.5,0);p(s*.5,-.5,s*.5);
    p(-s*.5,-.5,s*.5);p(s*.5,-.5,s*.5);p(s*.5,.5,0);
    p(-s*.5,-.5,s*.5);p(s*.5,.5,0);p(-s*.5,.5,0);
  }
  p(-.5,-.5,-.5);p(.5,-.5,-.5);p(.5,-.5,.5);
  p(-.5,-.5,-.5);p(.5,-.5,.5);p(-.5,-.5,.5);
  const g=new T.BufferGeometry();
  g.setAttribute("position",new T.Float32BufferAttribute(points,3));g.computeVertexNormals();
  return g;
}

// One compact patch follows the observer. Snapping the grid in world space
// keeps each blade fixed on a return trip. Discard water and occupied cells.
export function meadow(uniforms:Record<string,T.IUniform>,relief=false){
  // Refresh the three visible terrain tiles on each axis only at crossings.
  const size=145,height=new Float32Array(size*size*2);
  const field=new T.DataTexture(height,size,size,T.RGFormat,T.FloatType);
  const cornerField=new T.Vector2();
  function anchor(tiles:Map<number,T.Mesh>,x:number,y:number,shore:boolean){
    cornerField.set(x*96-144,y*96-144);height.fill(0);
    for(let i=-1;i<=1;i++)for(let j=-1;j<=1;j++){
      const geometry=tiles.get((x+i)*65536+y+j)?.geometry;
      if(!geometry)continue;
      const {position,normal,basin,crops}=geometry.attributes;
      for(let v=0;v<49;v++)for(let u=0;u<49;u++){
        const k=v*49+u,idx=((j+1)*48+v)*size+(i+1)*48+u;
        const water=basin.getY(k),bank=shore?water:Math.abs(water);
        height[2*idx]=position.getY(k);
        height[2*idx+1]=bank>4.35 && crops.getX(k)<.33?
          Math.min(1,Math.max(0,(normal.getY(k)-.81)*6)):0;
      }
    }
    field.needsUpdate=true;
  }
  const grid=new T.InstancedBufferGeometry();
  grid.setAttribute("position",new T.Float32BufferAttribute([
    -.027,0,0,.027,0,0,.056,.32,0, 0,0,-.028,0,0,.028,-.055,.24,0,
    -.054,0,-.012,-.027,0,.015,-.19,.18,-.046, .034,0,.015,.064,0,-.015,.21,.21,.08,
    .031,.24,0,.052,.24,0,.059,.335,0
  ],3));
  grid.instanceCount=144*144;
  const origin=new T.Vector2(),rotor=new T.Vector3();
  const mat=new T.ShaderMaterial({
    uniforms:{...uniforms,origin:{value:origin},rotor:{value:rotor},
      heights:{value:field},cornerField:{value:cornerField}},side:T.DoubleSide,
    vertexShader:`
      uniform vec2 origin,corner,cornerField;
      uniform sampler2D heights;
      uniform vec3 rotor;
      uniform float extent,cover,river,phase,seconds,snow;
      uniform sampler2D imprint;
      varying vec3 tint;
      float hash(vec2 p){
        vec3 v=fract(vec3(p.xyx)*vec3(.1031,.1137,.0973));
        v+=dot(v,v.yzx+33.33);
        return fract((v.x+v.y)*v.z);
      }
      void main(){
        vec2 cell=origin+vec2(gl_InstanceID%144,gl_InstanceID/144)-72.;
        float k=hash(cell+phase);
        vec2 spot=(cell+vec2(k,hash(cell.yx+1.)))*.32;
        vec4 mask=texture2D(imprint,(vec2(spot.x,-spot.y)-corner)/extent);
        float channel=abs(sin(spot.x*.014+sin(spot.y*.025+phase)*.38+.13*sin(spot.y*.06)));
        float patchiness=.6+.25*sin(spot.x*.51+spot.y*.32)+.15*cos(spot.y*1.42);
        float gain=(1.-smoothstep(12.,22.,distance(cameraPosition.xz,spot)))*
          smoothstep(.04,.37,cover)*(1.-snow)*smoothstep(.2,.71,patchiness+k*.3);
        // Permanent clearance for the skids and both pedestrian tracks.
        // At other landing sites, flatten only the grass in the downwash.
        float path=length(spot-vec2(0.,clamp(spot.y,-19.,0.)));
        float soil=0.;
        ${relief?`
        vec2 grid=(vec2(spot.x,-spot.y)-cornerField)*.5;
        ivec2 base=ivec2(floor(grid));
        vec2 f=fract(grid);
        vec2 low=texelFetch(heights,base,0).rg,high=texelFetch(heights,base+ivec2(1),0).rg;
        vec2 east=texelFetch(heights,base+ivec2(1,0),0).rg;
        vec2 north=texelFetch(heights,base+ivec2(0,1),0).rg;
        vec2 contact=f.x+f.y<=1.?low*(1.-f.x-f.y)+east*f.x+north*f.y:
          high*(f.x+f.y-1.)+north*(1.-f.x)+east*(1.-f.y);
        soil=contact.x-.012;
        gain=smoothstep(1.,2.4,length(spot))*contact.y*(1.-snow)*
          (1.-smoothstep(12.,21.,distance(cameraPosition.xz,spot)))*
          smoothstep(.14,.72,patchiness+.3*k)*(.32+.39*k);
        `:"gain*=smoothstep(2.5,3.6,path);"}
        float wash=(1.-smoothstep(.45,2.6,rotor.y-soil))*(1.-smoothstep(.86,2.2,distance(spot,rotor.xz)));
        gain*=1.-wash;
        if(mask.r>.12 || mask.a>.24) gain=0.;
        if(river>.005 && ${relief?"false":"true"}){
          // Green is a signed bank displacement, with 128 at neutral.
          float bank=max(channel-river*.93,.28*(max(0.,(mask.g*255.-128.)/127.)-.6));
          float crossing=clamp((128.-mask.g*255.)/128.,0.,1.);
          gain*=(1.-smoothstep(.0,.32,crossing))*smoothstep(.052,.15,bank+.009*(k-.5));
          gain*=smoothstep(2.2,2.85,length(spot-vec2(0.,clamp(spot.y,-23.,0.))));
        }
        float wind=sin(spot.x*.8+spot.y*.41+seconds*1.8);
        bool plume=gl_VertexID>=12;
        if(plume && k<.955) gain=0.;
        vec3 point=vec3(spot.x,soil,spot.y)+position*gain*(.54+k*.92);
        float a=k*6.283185;
        vec2 delta=point.xz-spot;
        point.xz=spot+mat2(cos(a),-sin(a),sin(a),cos(a))*delta;
        point.x+=wind*position.y*gain*.25;
        tint=mix(vec3(.032,.12,.025),mix(vec3(.59,.79,.17),vec3(.98,.77,.29),step(.941,k)),position.y*2.9*(.6+.4*k));
        if(plume) tint=mix(vec3(.51,.34,.06),vec3(.83,.68,.25),hash(cell.yx));
        gl_Position=projectionMatrix*viewMatrix*vec4(point,1.);
      }`,
    fragmentShader:`
      varying vec3 tint;
      uniform float night,wet;
      void main(){
        gl_FragColor=vec4(tint*(1.-.89*night)*(1.-.31*wet),1.);
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
      }`,
  });
  const mesh=new T.Mesh(grid,mat);
  mesh.frustumCulled=false;
  return {mesh,origin,rotor,anchor,dispose(){grid.dispose();mat.dispose();field.dispose();}};
}

// The same eight sectors and nine height samples drive all viewing distances.
// Keep a closed core for the distant silhouette, then grow overlapping sprays
// along the measured envelope. A wind vertex cannot enlarge the collision hull.
export function foliage(tree:Tree,seed:number,far:boolean,compact:boolean) {
  const shape=anatomy(tree,seed),needle=conifer(tree),rng=randomAt(seed,32,1);
  const xyz:number[]=[],faces:number[]=[];
  const vertex=(angle:number,r:number,z:number,offset=0)=>{
    const x=r*Math.cos(angle)-offset*Math.sin(angle),y=r*Math.sin(angle)+offset*Math.cos(angle);
    const scale=Math.max(1,Math.hypot(x,y)/.479);
    xyz.push(x/scale,Math.max(-.5,Math.min(.5,z-.5)),y/scale);
    return xyz.length/3-1;
  };
  const sides=compact?8:far?12:16;
  const tip=vertex(0,0,1),base=vertex(0,0,0);
  for(let j=0;j<9;j++){
    const level=(j+.5)/9;
    for(let k=0;k<sides;k++){
      const t=2*Math.PI*k/sides;
      const radius=shape.radius(t,level);
      const taper=(j===0?.76:j===8?needle?.52:.72:1);
      const a=vertex(t,radius*taper*(compact?1:.76+.09*Math.cos(t*5+j)),level);
      const b=a-k+(k+1)%sides;
      if(j===0)faces.push(base,a,b);
      else faces.push(a-sides,a,b-sides,b-sides,a,b);
      if(j===8)faces.push(tip,b,a);
    }
  }
  if(!compact)for(let j=0;j<9;j++){
    for(let k=0;k<(needle?10:7);k++){
      const u=(j+.08+.87*rng())/9;
      const t=j*2.4+2*Math.PI*(k+.61*rng())/(needle?10:7);
      const r=shape.radius(t,u)*(.91+.2*rng())*(j===8 && needle?.63:1);
      const down=tree==="spruce"?.112:tree==="birch"?.085:tree==="pine"?.041:.017;
      const length=needle?.102:tree==="birch"?.141:.09+.05*rng();
      const spread=.45+.28*rng(),reach=.91+.2*rng();
      const start=vertex(t,r*(needle?.25:.66),u+length),low=vertex(t,r*(needle?.41:.62),u-length*.82);
      const ring:number[]=[],n=far?6:9;
      for(let l=0;l<n;l++){
        const a=l*2*Math.PI/n;
        const edge=.66+(reach-.66)*Math.cos(a);
        const sag=down*(edge-.56)*2;
        ring.push(vertex(t,edge*r,u-sag+.038*Math.sin(3*a+j+k),Math.sin(a)*r*spread));
      }
      for(let l=0;l<n;l++){
        const v=ring[l],w=ring[(l+1)%n];
        faces.push(start,w,v,low,v,w);
      }
      if(!far)for(let m=-2;m<=2;m++){
        const angle=t+m*.093;
        const h=u-.01+.051*Math.sin(j+2*m+k),w=needle?.018:.024;
        const a=vertex(angle,.66*r,h),b=vertex(angle,r,h-down*.42,w);
        const c=vertex(angle,1.15*r,h-down),d=vertex(angle,r,h-down*.42,-w);
        faces.push(a,b,c,a,c,d);
      }
    }
  }
  const result=new T.BufferGeometry();
  result.setAttribute("position",new T.Float32BufferAttribute(xyz,3));
  result.setIndex(faces);result.computeVertexNormals();
  return result;
}
