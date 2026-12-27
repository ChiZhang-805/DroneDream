// One binary surface = dimensions, a directional decoder and an indexed
// triangle mesh. No model-authored shader, file path or external URL.
export const header=12+51*4, stride=14;
export function surfaceData(bytes:ArrayBuffer) {
  if(bytes.byteLength<header || bytes.byteLength>3200000) throw Error("invalid");
  const meta=new DataView(bytes);
  const count=meta.getUint32(4,true),n=meta.getUint32(8,true);
  if(meta.getUint32(0)!==0x44444e52 || count<4 || count>48000 || n<12 || n>288000 ||
     n%3 || header+count*stride*4+n*2!==bytes.byteLength) throw Error("invalid");
  const model=new Float32Array(bytes,12,51);
  const size=model.slice(0,3);
  const vertices=new Float32Array(bytes,header,count*stride);
  const indices=new Uint16Array(bytes,header+vertices.byteLength,n);
  if(!size.every(v=>v>=.002 && v<=3) || !model.every(v=>Math.abs(v)<64) ||
      !vertices.every((v,i)=>Math.abs(v)<=(i%stride<3?.50001:64)) ||
      !indices.every(i=>i<count)) throw Error("invalid");
  // Normalized coordinates must span the envelope on all three axes.
  // Ignore unused vertices when checking for empty or collapsed assets.
  const bounds=[0,0,0],lo=[1,1,1],hi=[-1,-1,-1];
  let faces=0;
  for(let i=0;i<indices.length;i+=3){
    const a=indices[i],b=indices[i+1],c=indices[i+2];
    if(a===b || b===c || a===c) continue;
    faces++;
    for(let j=0;j<3;j++){
      const x=vertices[a*stride+j],y=vertices[b*stride+j],z=vertices[c*stride+j];
      lo[j]=Math.min(lo[j],x,y,z);
      hi[j]=Math.max(hi[j],x,y,z);
      bounds[j]=hi[j]-lo[j];
    }
  }
  if(faces<4 || bounds.some(span=>span<.98)) throw Error("invalid");
  return {size,model,vertices,indices};
}

export async function fingerprint(bytes:ArrayBuffer){
  const hash=await crypto.subtle.digest("SHA-256",bytes);
  return [...new Uint8Array(hash)].map(x=>x.toString(16).padStart(2,"0")).join("");
}

// Surface occupancy is independent of vertex order, shading and radiance.
// Keep the original exact key too, so older flight records still participate.
export function footprint(vertices:Float32Array){
  const grid=new Uint8Array(32*32*32/8);
  const cell=(v:number)=>Math.max(0,Math.min(31,Math.floor((v+.5)*32)));
  for(let k=0;k<vertices.length;k+=stride){
    const i=cell(vertices[k])+32*cell(vertices[k+1])+1024*cell(vertices[k+2]);
    grid[i>>3]|=1<<(i&7);
  }
  return grid.buffer;
}

export function silhouette(vertices:Float32Array){
  // Quantize positions alone, ignoring material and learned view coefficients.
  const xyz=new Int16Array(vertices.length/stride*3);
  for(let k=0;k<xyz.length;k++) xyz[k]=Math.round(vertices[Math.floor(k/3)*stride+k%3]*1024);
  return fingerprint(xyz.buffer);
}

// Fit up = a*east + b*north + c in metres. A strongly planar subject
// presents its broad side towards (-a,-b,1). Round objects have no preference.
export function broadside(vertices:Float32Array,size:Float32Array) {
  let x=0,y=0,z=0,xx=0,xy=0,yy=0,xz=0,yz=0,zz=0;
  const n=vertices.length/stride;
  for(let i=0;i<vertices.length;i+=stride){
    const e=vertices[i]*size[0],u=vertices[i+1]*size[2],v=-vertices[i+2]*size[1];
    x+=e;y+=v;z+=u;
    xx+=e*e;xy+=e*v;yy+=v*v;xz+=e*u;yz+=v*u;zz+=u*u;
  }
  xx-=x*x/n;xy-=x*y/n;yy-=y*y/n;xz-=x*z/n;yz-=y*z/n;zz-=z*z/n;
  const det=xx*yy-xy*xy;
  if(det<=1e-8 || zz<=1e-8) return;
  const a=(xz*yy-yz*xy)/det,b=(yz*xx-xz*xy)/det;
  if((xz*a+yz*b)/zz<.82 || Math.hypot(a,b)<.27) return;
  return Math.atan2(-a,-b);
}

// Positions are normalized per axis. The renderer applies the inverse
// transpose of the instance scale when transforming these normals.
export function normals({vertices,indices}:ReturnType<typeof surfaceData>){
  const result=new Float32Array(vertices.length/stride*3);
  for(let k=0;k<indices.length;k+=3){
    const a=indices[k]*stride,b=indices[k+1]*stride,c=indices[k+2]*stride;
    const ux=vertices[b]-vertices[a],uy=vertices[b+1]-vertices[a+1],uz=vertices[b+2]-vertices[a+2];
    const vx=vertices[c]-vertices[a],vy=vertices[c+1]-vertices[a+1],vz=vertices[c+2]-vertices[a+2];
    const x=uy*vz-uz*vy,y=uz*vx-ux*vz,z=ux*vy-uy*vx;
    for(let i=k;i<k+3;i++){
      const offset=indices[i]*3;
      result[offset]+=x;result[offset+1]+=y;result[offset+2]+=z;
    }
  }
  for(let k=0;k<result.length;k+=3){
    const length=Math.hypot(result[k],result[k+1],result[k+2])||1;
    result[k]/=length;result[k+1]/=length;result[k+2]/=length;
  }
  return result;
}

export async function prepare(bytes:ArrayBuffer,draw:boolean){
  const surface=surfaceData(bytes);
  const {vertices,size}=surface;
  const [outline,profile]=draw?[]:await Promise.all([silhouette(vertices),fingerprint(footprint(vertices))]);
  return {bytes,surface,normal:draw?normals(surface):undefined,
    outline,profile,facing:draw?undefined:broadside(vertices,size)};
}
