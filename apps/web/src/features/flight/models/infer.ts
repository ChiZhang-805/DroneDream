export const scale=4096;

// Terrain decodes many vertices at once and reuses its Float32 buffers.
// The active input width can be smaller than the buffer capacity.
export function dense(layer:number[][],x:ArrayLike<number>,width:number,
  y:number[]|Float32Array,output:boolean) {
  for(let i=0;i<layer.length;i++){
    const row=layer[i];
    let sum=row[width];
    for(let j=0;j<width;j++)sum+=row[j]*x[j];
    y[i]=output?sum/scale:Math.tanh(sum/scale);
  }
}

function infer(layers:number[][][], x:number[]) {
  for(const [index,layer] of layers.entries()){
    const y=new Array<number>(layer.length);
    dense(layer,x,x.length,y,index===layers.length-1);
    x=y;
  }
  return x;
}

type Layers = number[][][];
type Label = readonly [zh:string,en:string];

// Each consumer owns its input contract. Diagnostics use the same weights
// and evaluator without pulling renderer-only networks into the pilot worker.
export function network(label:Label, layers:Layers, inputs:number, outputs:number,
  supports:()=>boolean=()=>true) {
  const predict=(values:number[])=>infer(layers,values);
  function inspect(){
    let width=inputs, count=0;
    const ok=Array.isArray(layers) && layers.length>0 && layers.every(layer=>{
      if(!Array.isArray(layer) || !layer.length || !layer.every(row=>
        Array.isArray(row) && row.length===width+1 && row.every(Number.isSafeInteger)))return false;
      count+=layer.length*(width+1);
      width=layer.length;
      return true;
    }) && width===outputs && supports() && predict(Array(inputs).fill(0)).every(Number.isFinite);
    return {label,count:ok?count:0,ok};
  }
  return {inspect,predict};
}

export function codebook(rows:number[][],width:number) {
  return Array.isArray(rows) && rows.length>0 && rows.every(row=>
    Array.isArray(row) && row.length===width && row.every(Number.isSafeInteger));
}

// Row-wise int8 matrices. Decode the packed tensors only in consumers that
// use them. No allocation within the dot products or per hidden activation.
export function bytes(encoded:string){
  const source=atob(encoded),buffer=new Int8Array(source.length);
  for(let i=0;i<buffer.length;i++)buffer[i]=source.charCodeAt(i);
  return buffer;
}

export function packed(label:Label,layers:(number|string)[][],input:number,output:number,
                       supports:()=>boolean=()=>true){
  let width=input,count=0;
  const entries=layers.map(([from,to,gains,data])=>{
    if(from!==width || typeof to!=="number" || typeof gains!=="string" || typeof data!=="string" ||
       !Number.isSafeInteger(to) || to<1 || to>4096 || width%4)throw Error("Unexpected model dimensions");
    const raw=bytes(data);
    const factors=new DataView(bytes(gains).buffer);
    if(raw.length!==from*to || factors.byteLength!==8*to)throw Error("Invalid model length");
    const w=new Float32Array(raw.length),b=new Float32Array(to);
    for(let row=0;row<to;row++){
      const gain=factors.getFloat32(row*8,true);
      b[row]=factors.getFloat32(row*8+4,true);
      if(!Number.isFinite(b[row]) || !Number.isFinite(gain) || gain<=0)throw Error("Invalid coefficients");
      for(let k=row*from;k<(row+1)*from;k++)w[k]=raw[k]*gain;
    }
    count+=to*(from+1);width=to;
    return {w,b,out:new Float32Array(to)};
  });
  if(width!==output || !entries.length)throw Error("Unexpected output width");
  // Result lives until the next call. Callers accumulate it directly.
  function predict(values:ArrayLike<number>){
    if(values.length!==input)throw Error("Unexpected input width");
    let x: ArrayLike<number>=values;
    for(const {w,b,out} of entries){
      let k=0;
      const linear=out.length===output && out===entries[entries.length-1].out;
      for(let i=0;i<out.length;i++){
        let s=b[i];
        for(let j=0;j<x.length;j+=4,k+=4)
          s+=w[k]*x[j]+w[k+1]*x[j+1]+w[k+2]*x[j+2]+w[k+3]*x[j+3];
        out[i]=linear?s:Math.tanh(s);
      }
      x=out;
    }
    return entries[entries.length-1].out;
  }
  function inspect(){
    const ok=supports() && predict(new Float32Array(input)).every(Number.isFinite);
    return {label,count:ok?count:0,ok};
  }
  return {predict,inspect};
}
