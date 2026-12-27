import {sampleGrid} from "../world/terrain";
import {span,tile,type Atlas,type Block} from "../world/atlas";

// The mask is independent of mesh arrival order. Banks stay anchored to
// world north even while the pilot crosses between two districts.
type Point={x:number;y:number};
export type WindowSpec=Point & {south:number;north:number;ray:Point & {z:number}};
function channel(s:WindowSpec,north:number) {
  const t=Math.min(1,Math.max(0,north/span-1));
  return s.south+(s.north-s.south)*t*t*(3-2*t);
}

function paths(data:Uint8Array,width:number,corner:Point,doors:Block[],spec:WindowSpec,phase:number){
  const gates=doors.map(b=>{
    const x=b.x-corner.x-.5,y=b.y-corner.y-.5;
    return {x,y,u:x+Math.sin(b.yaw)*3.6,v:y-Math.cos(b.yaw)*3.6,r:b.door==="city"?2.25:1.29};
  });
  const dab=(x:number,y:number,r:number)=>{
    const extent=r+1;
    for(let j=Math.max(0,Math.ceil(y-extent));j<=Math.min(width-1,y+extent);j++)
      for(let i=Math.max(0,Math.ceil(x-extent));i<=Math.min(width-1,x+extent);i++){
        const k=(j*width+i)*4+3;
        const w=Math.min(1,extent-Math.sqrt((x-i)**2+(y-j)**2));
        if(w>0) data[k]=Math.max(data[k],Math.round(255*w));
      }
  };
  for(const a of gates){
    for(let j=0;j<=5;j++) dab(a.x+(a.u-a.x)*j/5,a.y+(a.v-a.y)*j/5,a.r+.44);
    const neighbours=gates.filter(b=>b!==a).map(b=>({b,d:Math.hypot(b.u-a.u,b.v-a.v)}))
      .filter(v=>v.d<67 && v.d>.1).sort((x,y)=>x.d-y.d || x.b.u-y.b.u || x.b.v-y.b.v);
    let links=0;
    for(const {b,d} of neighbours.slice(0,4)){
      const r=Math.min(a.r,b.r);
      const n=Math.ceil(d*1.25);
      const bend=r<2?Math.min(d*.12,4):0;
      for(const side of [1,-1]){
        const points:number[]=[];
        for(let i=0;i<=n;i++){
          const t=i/n,wave=bend*side*Math.sin(t*Math.PI)/d;
          const x=a.u+(b.u-a.u)*t+(b.v-a.v)*wave;
          const y=a.v+(b.v-a.v)*t-(b.u-a.u)*wave;
          const u=Math.round(x),v=Math.round(y);
          if(u<0 || u>=width || v<0 || v>=width)break;
          const k=4*(v*width+u),river=channel(spec,y+corner.y+.5);
          if(data[k]>100) break;
          if(river>.005 && data[k+1]<90) break;
          if(river>.005 && data[k+1]<175){
            const north=-y-corner.y-.5;
            const stream=Math.sin((x+corner.x+.5)*.014+Math.sin(north*.025+phase)*.38+.13*Math.sin(north*.06));
            if(Math.abs(stream)<river*.93+.022) break;
          }
          points.push(x,y);
        }
        if(points.length<2*(n+1)) continue;
        for(let k=0;k<points.length;k+=2) dab(points[k],points[k+1],r);
        links++;break;
      }
      if(links===2) break;
    }
  }
}

// Rasterise each tile once, keeping a border for banks that cross its
// edges. Cache lifetime follows the atlas. Shadows and roads remain live.
const masks=new WeakMap<ReturnType<typeof tile>,{pad:number;size:number;pixels:Uint8Array}>();
function footprint(region:ReturnType<typeof tile>) {
  const known=masks.get(region);
  if(known)return known;
  const base=region.blocks.filter(b=>b.z-b.wave<=.35).map(b=>{
    const margin=b.form==="drum" && b.group<0?10:7;
    return {x:b.x-region.x+span/2-.5,y:b.y-region.y+span/2-.5,
      reach:Math.hypot(b.w,b.d)*.5+margin,margin};
  });
  let pad=0;
  for(const {x,y,reach} of base)
    pad=Math.max(pad,Math.ceil(reach-Math.min(x,y,span-1-x,span-1-y)));
  pad=Math.min(2*span,pad);
  const size=span+2*pad,pixels=new Uint8Array(size*size*2);
  for(const [k,levels] of region.bands){
    const at=2*((pad+Math.floor(k/span))*size+pad+k%span);
    for(const band of levels)
      pixels[at]=Math.max(pixels[at],region.terrain?132:band.base<.3?255:band.base<5?60:0);
  }
  for(const {x,y,reach,margin} of base){
    const px=x+pad,py=y+pad;
    for(let v=Math.max(0,Math.ceil(py-reach));v<=Math.min(size-1,py+reach);v++)
      for(let u=Math.max(0,Math.ceil(px-reach));u<=Math.min(size-1,px+reach);u++){
        const at=2*(v*size+u)+1;
        const falloff=(reach-Math.sqrt((u-px)**2+(v-py)**2))/margin;
        if(falloff>0)pixels[at]=Math.max(pixels[at],Math.min(255,128+127*falloff));
      }
  }
  const patch={pad,size,pixels};
  masks.set(region,patch);
  return patch;
}

export function paint(atlas:Atlas,spec:WindowSpec){
  const {x,y,ray}=spec,width=5*span;
  const data=new Uint8Array(width*width*4);
  const corner={x:(x-2.5)*span,y:(y-2.5)*span};
  const regions=[];
  for(let i=x-2;i<=x+2;i++)for(let j=y-2;j<=y+2;j++)regions.push(tile(atlas,i,j));
  for(let k=1;k<data.length;k+=4)data[k]=128;
  for(const region of regions){
    const {pixels,pad,size}=footprint(region);
    const ox=region.x-corner.x-span/2-pad,oy=region.y-corner.y-span/2-pad;
    for(let v=Math.max(0,-oy);v<Math.min(size,width-oy);v++){
      for(let u=Math.max(0,-ox);u<Math.min(size,width-ox);u++){
        const at=4*((oy+v)*width+ox+u),k=2*(v*size+u);
        data[at]=Math.max(data[at],pixels[k]);
        data[at+1]=Math.max(data[at+1],pixels[k+1]);
      }
    }
  }
  const doors:Block[]=[];
  if(Math.max(spec.south,spec.north)>.005) for(const region of regions){
    for(const b of region.blocks) if(b.crossing && channel(spec,b.y)>.005){
      const x0=b.x-corner.x-.5,y0=b.y-corner.y-.5;
      const c=Math.cos(b.yaw),s=Math.sin(b.yaw),reach=b.w*1.52;
      for(let v=Math.max(0,Math.ceil(y0-reach));v<=Math.min(width-1,y0+reach);v++)
        for(let u=Math.max(0,Math.ceil(x0-reach));u<=Math.min(width-1,x0+reach);u++){
          const k=4*(v*width+u);
          if(data[k]>100) continue;
          const along=((u-x0)*c+(v-y0)*s)/b.w,across=((v-y0)*c-(u-x0)*s)/b.w;
          const bend=.095*Math.sin(across*4)*Math.min(1,Math.abs(across));
          const distance=Math.hypot((along-bend)/(.29+.07*Math.abs(across)),across/1.32);
          if(distance>=1.16) continue;
          // Preserve a sloping bank around trunks and piers on the
          // collision grid, even as neighbouring tiles stream in.
          let root=9;
          for(let a=Math.max(v-2,0);a<=Math.min(width-1,v+2);a++)
            for(let z=Math.max(u-2,0);z<=Math.min(width-1,u+2);z++)
              if(data[4*(a*width+z)]>100) root=Math.min(root,(a-v)**2+(z-u)**2);
          if(root<=1) data[k+1]=Math.max(data[k+1],224);
          else data[k+1]=Math.max(root===2?105:0,
            Math.min(data[k+1],Math.max(0,400*(distance-.84))));
        }
    }
  }
  for(const region of regions)for(const b of region.blocks)if(b.door)doors.push(b);
  if(doors.length)paths(data,width,corner,doors,spec,(atlas.seed%8191)/115);
  if(ray.y<=0)return data;
  // Project overlapping vertical slices of the solids in world metres.
  const co=corner;
  const east=-ray.x/Math.max(.19,ray.y),north=ray.z/Math.max(.19,ray.y);
  for(const region of regions){
    for(const b of region.blocks){
      if(b.fork || b.w<.63 || b.d<.63 || b.h<.36 || b.wave) continue;
      const terrain=b.group<0 && b.form==="gem",leaf=b.finish==="leaf";
      const steps=Math.max(1,Math.ceil(b.h*Math.hypot(east,north)/Math.max(.7,Math.min(b.w,b.d)*.55)));
      const cos=Math.cos(b.yaw),sin=Math.sin(b.yaw);
      const square=b.form==="box" || b.form==="roof";
      const floor=region.terrain?sampleGrid(region.terrain.height,b.x-region.x+48,b.y-region.y+48):0;
      for(let k=0;k<=steps;k++){
        const f=k/steps,h=b.z-floor+b.h*f;
        const x=b.x-co.x+east*h-.5,y=b.y-co.y+north*h-.5;
        const taper=terrain?1-f*.94:b.form==="cone"?1-f*.84:b.form==="taper"?1-(b.inverted?1-f:f)*.48:leaf?.5+2*f*(1-f):1;
        const rx=b.w*.5*taper,ry=b.d*.5*taper,rad=Math.hypot(rx,ry);
        for(let v=Math.max(0,Math.ceil(y-rad));v<=Math.min(width-1,y+rad);v++)
          for(let u=Math.max(0,Math.ceil(x-rad));u<=Math.min(width-1,x+rad);u++){
            const dx=((u-x)*cos+(v-y)*sin)/rx,dy=((v-y)*cos-(u-x)*sin)/ry;
            if(square?Math.max(Math.abs(dx),Math.abs(dy))>1:dx*dx+dy*dy>1) continue;
            const index=4*(v*width+u)+2;
            data[index]=Math.max(data[index],leaf?168:226);
          }
      }
    }
  }
  return data;
}
