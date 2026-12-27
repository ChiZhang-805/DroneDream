import {prepare} from "../world/mesh";
import {paint,type WindowSpec} from "./ground";
import {tile,seedFor,type Atlas} from "../world/atlas";
import {contour,decode} from "../world/solid";

export type Request={atlas?:Atlas;spec:WindowSpec;from:[number,number]};
let atlas:Atlas;
type Packet={key:number;draw:boolean;bytes:ArrayBuffer};
self.onmessage=async({data}:MessageEvent<Request|Packet>)=>{
  if("bytes" in data){
    const {key,bytes,draw}=data;
    try{
      const packet=await prepare(bytes,draw);
      const transfer:Transferable[]=[bytes];
      if(packet.normal)transfer.push(packet.normal.buffer);
      self.postMessage({key,packet},{transfer});
    }catch{self.postMessage({key});}
    return;
  }
  if(data.atlas)atlas=data.atlas;
  const {spec,from}=data;
  const mask=paint(atlas,spec);
  // Ground arrives first. Decode only the new strip, never the 20 or more
  // overlapping sectors. Each transfer releases its worker-side copy.
  self.postMessage({mask},{transfer:[mask.buffer]});
  for(let i=spec.x-2;i<=spec.x+2;i++)for(let j=spec.y-2;j<=spec.y+2;j++){
    if(Math.max(Math.abs(i-from[0]),Math.abs(j-from[1]))<=2)continue;
    const district=j>=2?atlas.design.next??atlas.design:atlas.design;
    for(const b of tile(atlas,i,j).blocks){
      if(!b.solid)continue;
      const seed=district.learned?seedFor(atlas.seed,Math.floor(b.x),Math.floor(b.y)):0;
      const shape=decode(b.solid,seed,b.hint && b.contour?contour(b.contour,seed,b.hint):undefined);
      const transfer=[shape.fine,shape.preview].flatMap(m=>[m.position.buffer,m.normal.buffer,m.index.buffer]);
      self.postMessage({shape},{transfer});
    }
  }
  self.postMessage({done:true});
};
