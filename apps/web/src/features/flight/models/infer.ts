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
