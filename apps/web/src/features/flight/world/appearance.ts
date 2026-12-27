import * as T from "three";
import weights from "../models/appearance.json";
import {bytes,codebook,network,packed} from "../models/infer";
import detail from "../models/finishes.json";
import {volume,shape} from "./solid";
export {contour} from "./solid";
import {randomAt} from "./atlas";

const {surfaces}=weights;
type Finish=keyof typeof surfaces.codes;
type Surface=keyof typeof detail.codes;
const finish=packed(["材质细节","Surface detail"],detail.layers,192,1620,()=>
  Object.values(detail.codes).every(c=>c.length===1 && bytes(c[0]).length===256*597));
export const appearance={
  volume,finish,shape,
  fabric:network(["表面生成","Surface decoder"],surfaces.layers,48,500,()=>
    Object.values(surfaces.codes).every(c=>c.length===256 && codebook(c,48))),
};

export function radius(profile:number[],angle:number,level:number){
  const u=angle*12/Math.PI,v=Math.max(0,Math.min(15,level*15));
  const j=Math.min(14,Math.floor(v)),i=Math.floor(u),k=((i%24)+24)%24;
  const row=(y:number)=>profile[24*y+k]*(1-u+i)+profile[24*y+(k+1)%24]*(u-i);
  return row(j)*(1-v+j)+row(j+1)*(v-j);
}

// A profile describes bulk, not topology. Bind the predicted cross sections
// to a spine and sample the same continuous shape at both resolutions.
// z is depth in Three, the centreline runs in the local x/up plane.
export function sweep(form:"arm"|"arch"|"coil"|"pod"|"flare"|"curl",compact=false,profile?:number[]){
  const spine=form==="arm"?[[-.46,.38],[-.18,.16],[-.13,-.27],[.16,-.4],[.44,-.24],[.38,-.1],[.29,-.16]]:
    form==="arch"?[[-.5,.05],[-.27,.36],[.03,.47],[.27,.25],[.5,-.5]]:
    form==="curl"?[[0,.5],[-.07,.31],[-.21,.04],[-.24,-.17],[-.14,-.36],[.09,-.4],[.25,-.25],[.21,-.08],[.07,-.04],[-.025,-.12],[.03,-.21]]:
    form==="coil"?Array.from({length:36},(_,i)=>{
      const t=i/35,r=.04+.39*t*t,a=4.65*Math.PI*t;
      return [Math.cos(a)*r,Math.sin(a)*r];
    }):[[0,-.5],[0,.5]];
  const curve=new T.CatmullRomCurve3(spine.map(([x,y])=>new T.Vector3(x,y,0)));
  const points:number[]=[],faces:number[]=[];
  const sides=compact?10:24,steps=(form==="coil"?96:form==="arm"?52:32)/(compact?2:1);
  for(let row=0;row<=steps;row++){
    const t=row/steps,p=curve.getPoint(t),v=curve.getTangent(t);
    const size=form==="arm"?.122-.096*t:form==="arch"?.085-.04*t:
      form==="curl"?.1-.076*t:form==="coil"?.019+.12*t*t:form==="flare"?.122+.364*t**4:
      .48*Math.sqrt(Math.max(.003,4*t*(1-t)));
    for(let i=0;i<sides;i++){
      const a=Math.PI*2*i/sides;
      const r=profile?size*(.72+.76*radius(profile,a,t)):size;
      points.push(p.x+r*Math.cos(a)*v.y,p.y-r*Math.cos(a)*v.x,r*Math.sin(a));
      const u=row*sides+i,w=row*sides+(i+1)%sides;
      if(row)faces.push(u-sides,u,w-sides,w-sides,u,w);
    }
  }
  for(const end of [0,1]){
    const c=points.length/3,offset=end*steps*sides;
    const p=curve.getPoint(end);
    points.push(p.x,p.y,0);
    for(let i=0;i<sides;i++){
      const u=offset+i,w=offset+(i+1)%sides;
      if(end)faces.push(c,w,u);else faces.push(c,u,w);
    }
  }
  const g=new T.BufferGeometry();
  g.setAttribute("position",new T.Float32BufferAttribute(points,3));
  g.setIndex(faces);g.center();g.computeBoundingBox();
  const {x,y,z}=g.boundingBox!.getSize(new T.Vector3());
  g.scale(.998/x,.998/y,.998/z);
  g.computeVertexNormals();
  return g;
}

// One closed surface. Bowl interiors use a second, inset copy in reverse
// winding. Keep their cavities unavailable to the collision planner.
export function shell(profile:number[],hollow:boolean,compact=false){
  const positions:number[]=[],indices:number[]=[];
  const sides=compact?8:24,rows=compact?6:16;
  function ring(level:number,y:number,scale:number){
    const start=positions.length/3;
    for(let k=0;k<sides;k++){
      const a=Math.PI*2*k/sides;
      const r=radius(profile,a,level)*scale;
      positions.push(r*Math.cos(a),y,r*Math.sin(a));
      const i=start+k,j=start+(k+1)%sides;
      if(start)indices.push(i-sides,i,j-sides,j-sides,i,j);
    }
  }
  for(let n=0;n<rows;n++){
    const t=n/(rows-1);
    ring(t,t-.5,1);
  }
  if(hollow)for(let n=rows-1;n>0;n--){
    const t=n/(rows-1);
    ring(t,t-.5,.91);
  }
  const top=positions.length/3;
  positions.push(0,-.5,0,0,positions[3*(top-1)+1],0);
  for(let i=0;i<sides;i++){
    const j=(i+1)%sides;
    indices.push(top,i,j,top+1,top-sides+j,top-sides+i);
  }
  const g=new T.BufferGeometry();
  g.setAttribute("position",new T.Float32BufferAttribute(positions,3));
  g.setIndex(indices);g.computeVertexNormals();
  return g;
}

// Hundreds of patches share the decoder. Pack weights once and reuse the
// intermediate buffers, instead of allocating hidden activations per patch.
function compile(layers:number[][][]){
  const packed=layers.map(layer=>({
    rows:layer.map(row=>Float32Array.from(row)),out:new Float64Array(layer.length)
  }));
  return (input:number[])=>{
    let x:ArrayLike<number>=input;
    for(const {rows,out} of packed){
      const n=x.length;
      for(let j=0;j<rows.length;j++){
        let sum=rows[j][n];
        const w=rows[j];
        for(let k=0;k<n;k+=4)sum+=w[k]*x[k]+w[k+1]*x[k+1]+w[k+2]*x[k+2]+w[k+3]*x[k+3];
        out[j]=out.length===500?sum/4096:Math.tanh(sum/4096);
      }
      x=out;
    }
    return x;
  };
}
const fabric=compile(surfaces.layers);

// Generate a seamless 128² texture from 256 overlapping latent patches.
// All channels share placement and synthesis weights. The albedo residual
// modulates the scene palette, and relief contributes to the micro-shading.
export function textile(kind:Finish,other:Finish,seed:number){
  const side=128,raw=new Float32Array(side*side*5);
  const random=randomAt(seed,58,7);
  const source=surfaces.codes[kind],detail=surfaces.codes[other];
  const x0=Math.floor(random()*16),y0=Math.floor(random()*16);
  const dx=Math.floor(random()*16),dy=Math.floor(random()*16);
  const blend=kind===other?.045:.12+.17*random();
  const window=[.25,.75,1,1,1,1,1,1,.75,.25];
  for(let j=0;j<16;j++)for(let i=0;i<16;i++){
    const a=source[((j+y0)%16)*16+(i+x0)%16],b=detail[((j+dy)%16)*16+(i+dx)%16];
    const swatch=fabric(a.map((value,k)=>
      ((1-blend)*value+blend*b[k])/32+.018*(random()-.5)));
    for(let v=0;v<10;v++)for(let u=0;u<10;u++){
      const pixel=((8*j+v+127)%128)*128+(8*i+u+127)%128;
      const weight=window[u]*window[v];
      for(let c=0;c<5;c++)raw[5*pixel+c]+=weight*swatch[5*(v*10+u)+c];
    }
  }
  return texture(raw,side);
}

function texture(raw:Float32Array,side:number){
  const data=new Uint8ClampedArray(side*side*4);
  for(let i=0;i<side*side;i++){
    const right=i%side===side-1?i-side+1:i+1;
    const slope=raw[5*right+3];
    const shade=.12*raw[i*5+3]+.38*(raw[i*5+3]-slope);
    for(let c=0;c<3;c++)data[i*4+c]=128*(1+raw[i*5+c]*1.32+shade);
    data[i*4+3]=127.5*(1+raw[i*5+4]);
  }
  const map=new T.DataTexture(new Uint8Array(data.buffer),side,side);
  map.wrapS=map.wrapT=T.RepeatWrapping;
  map.magFilter=T.LinearFilter;map.minFilter=T.LinearMipmapLinearFilter;
  map.generateMipmaps=true;map.needsUpdate=true;
  return map;
}

// Synthesize coherent 256² finishes, including height and roughness,
// before the first draw. One latent controls all five channels of a patch.
// Weight both guard pixels across the seam, including the opposite edge.
export function weave(kind:Surface,other:Surface,seed:number) {
  const side=256,raw=new Float32Array(side*side*5);
  const random=randomAt(seed,34,71);
  const left=bytes(detail.codes[kind][0]),right=bytes(detail.codes[other][0]);
  const origin=()=>Math.floor(random()*16);
  const x0=origin(),y0=origin(),x1=origin(),y1=origin();
  const t=kind===other?.045:.1+.15*random();
  const low=new Float32Array(405),code=new Float32Array(192);
  const axis=Array.from({length:18},(_,k)=>{
    const v=Math.max(0,Math.min(8,k/2-.25)),i=Math.floor(v);
    return {i,j:Math.min(i+1,8),fraction:v-i,weight:k===0||k===17?.25:k===1||k===16?.75:1};
  });
  for(let y=0;y<16;y++)for(let x=0;x<16;x++){
    const a=597*(((y+y0)%16)*16+(x+x0)%16),b=597*(((y+y1)%16)*16+(x+x1)%16);
    for(let k=0;k<405;k++)low[k]=(left[a+k]*(1-t)+right[b+k]*t)/127;
    for(let k=0;k<192;k++)code[k]=(left[a+405+k]*(1-t)+right[b+405+k]*t)/32;
    const residual=finish.predict(code);
    for(let j=0;j<18;j++)for(let i=0;i<18;i++){
      const u=axis[i],v=axis[j],s=u.fraction,r=v.fraction;
      const cell=((16*y+j+255)%256)*256+(16*x+i+255)%256;
      for(let c=0;c<5;c++){
        const north=low[(9*v.i+u.i)*5+c]*(1-s)+low[(9*v.i+u.j)*5+c]*s;
        const south=low[(9*v.j+u.i)*5+c]*(1-s)+low[(9*v.j+u.j)*5+c]*s;
        raw[5*cell+c]+=u.weight*v.weight*(north*(1-r)+south*r+residual[(j*18+i)*5+c]/3);
      }
    }
  }
  return texture(raw,side);
}
