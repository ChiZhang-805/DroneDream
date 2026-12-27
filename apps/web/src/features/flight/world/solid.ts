import * as T from "three";
import weights from "../models/volumes.json";
import {shapes} from "../models/appearance.json";
import {bytes,packed,network,codebook} from "../models/infer";
import {randomAt,solids,type Solid,type Contour} from "./atlas";

type Plant="tree"|"pine"|"shrub";
export const shape=network(["轮廓生成","Contour decoder"],shapes.layers,24,384,()=>
  Object.values(shapes.codes).every(c=>codebook(c,24)));

// Keep 24 azimuths periodic. Interpolate in the learned space before decoding,
// not between mesh vertices. A root position owns the latent, never camera LOD.
export function contour(style:Plant|Contour,seed:number,hint?:number[]){
  const random=randomAt(seed,139,18);
  const bank=shapes.codes[style];
  const a=Math.floor(random()*bank.length);
  const b=(a+1+Math.floor(random()*(bank.length-1)))%bank.length;
  const t=.12+.7*random();
  const weight=style==="sculpture"?.78:.34;
  const values=shape.predict(bank[a].map((x,i)=>{
    const sample=x*(1-t)+bank[b][i]*t;
    const code=hint?sample*(1-weight)+hint[i]*weight:sample;
    return code/32+(random()-.5)*.096;
  }));
  const peak=Math.max(.5,...values.map(v=>v+1));
  return values.map(v=>Math.max(.042,.477*(v+1)/peak));
}

const width=64;
export const volume=packed(["立体形状","Solid geometry"],weights.layers,width,1000,()=>
  solids.every(key=>weights.codes[key].length && weights.codes[key].every(s=>bytes(s).length===64*width)));

// Decode overlapping local signed-distance fields. Positive values mean
// solid. The outer shell is always air, including against the floor.
export function field(kind:Solid,seed:number) {
  const rng=randomAt(seed,52,461);
  const bank=weights.codes[kind];
  const a=Math.floor(rng()*bank.length);
  const left=bytes(bank[a]),right=bytes(bank[(a+1)%bank.length]);
  const blend=kind==="bowl"?.05+.13*rng():.012+.04*rng();
  const input=new Float32Array(width),grid=new Float32Array(32**3);
  const weight=[.2,.8,1,1,1,1,1,1,.8,.2];
  // Thin sheets lose up to one voxel when the scans are resampled. Offset
  // the rendered isosurface in voxel units to recover connected walls. A
  // narrower offset preserves the negative space between a horse's legs.
  const thickness=kind==="horse"?.44:kind==="basket"?.97:kind==="hat"?1.04:
    kind==="jug"?.599:kind==="teapot"?.51:.705;
  const level=(thickness+.015*(rng()-.5))/3;
  for(let p=0;p<64;p++){
    for(let k=0;k<width;k++){
      const j=p*width+k;
      input[k]=(left[j]*(1-blend)+right[j]*blend)/32+.018*(rng()-.5);
    }
    const v=volume.predict(input);
    for(let x=0;x<10;x++)for(let y=0;y<10;y++)for(let z=0;z<10;z++){
      const i=(p>>4)*8+x-1,j=((p>>2)&3)*8+y-1,k=(p&3)*8+z-1;
      if(i<=0||i>=31||j<=0||j>=31||k<=0||k>=31)continue;
      grid[i*1024+j*32+k]+=(v[100*x+10*y+z]+level)*weight[x]*weight[y]*weight[z];
    }
  }
  for(let i=0;i<grid.length;i++)if(Math.abs(grid[i])<1e-5)grid[i]=-1e-5;
  // Discard isolated reconstruction noise before interpolating zero crossings.
  const seen=new Uint16Array(grid.length);
  let best=0,count=0,label=0;
  const queue=new Uint16Array(grid.length);
  for(let i=0;i<grid.length;i++)if(grid[i]>0 && !seen[i]){
    let size=1;
    seen[i]=++label;queue[0]=i;
    for(let k=0;k<size;k++)for(const d of [-1,1,-32,32,-1024,1024]){
      const j=queue[k]+d;
      if(grid[j]>0 && !seen[j]){
        seen[j]=label;queue[size++]=j;
      }
    }
    if(size>count){best=label;count=size;}
  }
  for(let i=0;i<grid.length;i++)if(seen[i]!==best && grid[i]>0)grid[i]=-.08;
  return grid;
}

// Six tetrahedra meet on the same cube diagonal. Neighbours share the same
// face diagonal and the same vertex index at every interpolated crossing.
function extract(grid:Float32Array){
  const indices:number[]=[],points:number[]=[],edges=new Map<number,number>();
  const dx=(i:number)=>i>>10,dy=(i:number)=>i&31,dz=(i:number)=>-((i>>5)&31);
  const vertex=(i:number,j:number)=>{
    const key=Math.min(i,j)*32768+Math.max(i,j);
    const id=edges.get(key);
    if(id!==undefined)return id;
    const t=grid[i]/(grid[i]-grid[j]);
    const index=points.length/3;
    edges.set(key,index);
    points.push(dx(i)*(1-t)+dx(j)*t,dy(i)*(1-t)+dy(j)*t,dz(i)*(1-t)+dz(j)*t);
    return index;
  };
  function triangle(a:number,b:number,c:number,inside:number){
    const i=a*3,j=b*3,k=c*3;
    const x=points[j]-points[i],y=points[j+1]-points[i+1],z=points[j+2]-points[i+2];
    const u=points[k]-points[i],v=points[k+1]-points[i+1],w=points[k+2]-points[i+2];
    const dot=(y*w-z*v)*(dx(inside)-points[i])+(z*u-x*w)*(dy(inside)-points[i+1])+
      (x*v-y*u)*(dz(inside)-points[i+2]);
    if(dot>0)indices.push(a,c,b);else indices.push(a,b,c);
  }
  const ring=[1,33,32,1056,1024,1025,1];
  const pos:number[]=[],neg:number[]=[];
  for(let x=0;x<31;x++)for(let y=0;y<31;y++)for(let z=0;z<31;z++){
    const i=x*1024+y*32+z,opposite=i+1057;
    const inside=grid[i]>0;
    if((grid[opposite]>0)===inside && ring.every(d=>(grid[i+d]>0)===inside))continue;
    for(let t=0;t<6;t++){
      pos.length=neg.length=0;
      for(const j of [i,i+ring[t],i+ring[t+1],opposite])(grid[j]>0?pos:neg).push(j);
      if(!pos.length || !neg.length)continue;
      const [a,b]=pos,[c,d]=neg;
      if(pos.length===2){
        const ac=vertex(a,c),ad=vertex(a,d),bc=vertex(b,c),bd=vertex(b,d);
        triangle(ac,ad,bc,a);triangle(ad,bd,bc,a);
      }else{
        const out=pos.length===1?neg:pos;
        const v=pos.length===1?a:c;
        triangle(vertex(v,out[0]),vertex(v,out[1]),vertex(v,out[2]),a);
      }
    }
  }
  if(!points.length)throw Error("Empty learned surface");
  // Smooth the triangulation without joining separate sides of a handle.
  const temp=new Float64Array(points.length),degree=new Uint16Array(points.length/3);
  for(const step of [.48,-.39,.48,-.39,.48]){
    temp.fill(0);degree.fill(0);
    for(let t=0;t<indices.length;t++){
      const i=indices[t],j=indices[t%3===2?t-2:t+1];
      degree[i]++;
      for(let d=0;d<3;d++)temp[3*i+d]+=points[3*j+d];
    }
    for(let k=0;k<points.length;k++)points[k]+=step*(temp[k]/degree[Math.floor(k/3)]-points[k]);
  }
  const g=new T.BufferGeometry();
  g.setAttribute("position",new T.Float32BufferAttribute(points,3));
  g.setIndex(indices);
  g.userData.learned=true;
  g.userData.coarse=false;
  return fit(g);
}

function fit(g:T.BufferGeometry){
  g.center();g.computeBoundingBox();
  const size=g.boundingBox!.getSize(new T.Vector3());
  g.scale(.994/size.x,1/size.y,.994/size.z);
  g.computeVertexNormals();
  return g;
}

// A coarser sampling grid can puncture pottery or erase a handle. Instead
// collapse short edges on the decoded surface. Only accept manifold links
// and keep every surviving face on the same side of its tangent plane.
function simplify(source:T.BufferGeometry) {
  const position=source.attributes.position.array, count=position.length/3;
  const index=Uint32Array.from(source.index!.array);
  const head=new Int32Array(count),next=new Int32Array(index.length);
  const parent=new Uint32Array(count),locked=new Uint8Array(count),adjacent=new Uint32Array(count);
  const from=new T.Vector3(),to=new T.Vector3(),a=new T.Vector3(),b=new T.Vector3();
  const edge=new T.Vector3(),n=new T.Vector3(),m=new T.Vector3();
  const neighbour=(i:number)=>index[i%3===2?i-2:i+1];
  let length=index.length;
  for(let pass=0;pass<6 && length>index.length*.29;pass++){
    head.fill(-1);locked.fill(0);adjacent.fill(0);
    for(let i=0;i<length;i++){
      const k=index[i];
      parent[k]=k;next[i]=head[k];head[k]=i;
    }
    for(let k=0;k<count;k++){
      if(locked[k] || head[k]<0)continue;
      from.fromArray(position,k*3);
      let distance=.038**2,match=-1;
      for(let i=head[k];i>=0;i=next[i]){
        const v=neighbour(i);
        adjacent[v]=k+1;
        if(locked[v])continue;
        const d=to.fromArray(position,v*3).distanceToSquared(from);
        if(d<distance){match=v;distance=d;}
      }
      if(match===-1)continue;
      let shared=0;
      for(let j=head[match];j>=0;j=next[j])if(adjacent[neighbour(j)]===k+1)shared++;
      if(shared!==2)continue;
      to.fromArray(position,match*3);
      let valid=true;
      for(let i=head[k];i>=0;i=next[i]){
        const u=neighbour(i),v=index[i%3===0?i+2:i-1];
        if(u===match || v===match)continue;
        a.fromArray(position,u*3);b.fromArray(position,v*3);
        edge.subVectors(b,a);
        n.subVectors(from,a).cross(edge);
        m.subVectors(to,a).cross(edge);
        if(n.dot(m)<=0 || n.dot(m)**2<.64*n.lengthSq()*m.lengthSq() ||
            Math.abs(n.normalize().dot(a.subVectors(to,from)))>.004){
          valid=false;break;
        }
      }
      if(!valid)continue;
      parent[k]=match;
      // No two affected one-rings share a moving vertex within this pass.
      for(let i=head[k];i>=0;i=next[i])locked[neighbour(i)]=1;
    }
    let write=0;
    for(let i=0;i<length;i+=3){
      const x=parent[index[i]],y=parent[index[i+1]],z=parent[index[i+2]];
      if(x===y||y===z||z===x)continue;
      index[write++]=x;index[write++]=y;index[write++]=z;
    }
    if(write===length)break;
    length=write;
  }
  const vertices:number[]=[],normals:number[]=[],normal=source.attributes.normal.array;
  head.fill(-1);
  for(let i=0;i<length;i++){
    const k=index[i];
    if(head[k]<0){
      head[k]=vertices.length/3;
      vertices.push(position[k*3],position[k*3+1],position[k*3+2]);
      normals.push(normal[k*3],normal[k*3+1],normal[k*3+2]);
    }
    index[i]=head[k];
  }
  const g=new T.BufferGeometry();
  g.setAttribute("position",new T.Float32BufferAttribute(vertices,3));
  g.setIndex(Array.from(index.subarray(0,length)));
  g.setAttribute("normal",new T.Float32BufferAttribute(normals,3));
  g.userData={learned:true,coarse:true};
  return g;
}

// Worker output owns its buffers. It never populates a second mesh cache.
type MeshData={position:T.TypedArray;normal:T.TypedArray;index:T.TypedArray};
export type Decoded={key:string;fine:MeshData;preview:MeshData};
function arrays(g:T.BufferGeometry):MeshData {
  return {position:g.attributes.position.array,normal:g.attributes.normal.array,index:g.index!.array};
}
function restore(data:MeshData,coarse:boolean) {
  const g=new T.BufferGeometry();
  g.setAttribute("position",new T.BufferAttribute(data.position,3));
  g.setAttribute("normal",new T.BufferAttribute(data.normal,3));
  g.setIndex(new T.BufferAttribute(data.index,1));
  g.userData={learned:true,coarse};
  return g;
}
const identity=(kind:Solid,seed:number,profile?:number[])=>kind+":"+(seed>>>0)+":"+(profile?.join(",")??"");
function pairFor(kind:Solid,seed:number,profile?:number[]){
  const source=extract(field(kind,seed>>>0));
  const fine=profile?condition(source,profile):source;
  return {fine,preview:simplify(fine)};
}
export function decode(kind:Solid,seed:number,profile?:number[]):Decoded{
  const pair=pairFor(kind,seed,profile);
  return {key:identity(kind,seed,profile),fine:arrays(pair.fine),preview:arrays(pair.preview)};
}
export function prefill(data:Decoded){
  if(cache.has(data.key))return;
  if(cache.size>=20)cache.delete(cache.keys().next().value!);
  cache.set(data.key,{fine:restore(data.fine,false),preview:restore(data.preview,true)});
}

// Cache CPU geometry only. Each batch owns and releases its GPU buffers.
const cache=new Map<string,{fine:T.BufferGeometry;preview:T.BufferGeometry}>();
export function sculpt(kind:Solid,seed:number,profile?:number[],coarse=false){
  const variant=seed>>>0,key=identity(kind,variant,profile);
  let pair=cache.get(key);
  if(!pair){
    pair=pairFor(kind,variant,profile);
    if(cache.size>=20)cache.delete(cache.keys().next().value!);
  }
  cache.delete(key);cache.set(key,pair);
  return (coarse ? pair.preview : pair.fine).clone();
}

function condition(g:T.BufferGeometry,profile:number[]){
  // The text decoder learned a radial envelope. Transfer its low-frequency
  // proportions without imposing axial symmetry on asymmetric parts. At a
  // given height all points, including the inside of a handle, move together.
  const bands=new Float32Array(16);
  for(let i=0;i<profile.length;i++)bands[Math.floor(i/24)]+=profile[i]/24;
  const mean=bands.reduce((a,b)=>a+b,0)/16;
  for(let i=0;i<bands.length;i++)bands[i]=1+.13*Math.tanh((bands[i]-mean)*5);
  const a=g.attributes.position;
  for(let i=0;i<a.count;i++){
    const level=Math.min(15,Math.max(0,(a.getY(i)+.5)*15)),k=Math.floor(level),t=level-k;
    const s=(1-t)*bands[k]+t*bands[Math.min(k+1,15)];
    a.setX(i,a.getX(i)*s);
    a.setZ(i,a.getZ(i)*s);
  }
  return fit(g);
}
