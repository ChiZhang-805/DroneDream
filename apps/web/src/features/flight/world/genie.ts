import type {State} from "../control/pilot";
import type {Design} from "./atlas";

// This view never supplies poses, depth or obstacle observations to the pilot.
export function direction(s:Pick<State,"v"|"yaw">,turn:number){
  const {x,y}=s.v,sn=Math.sin(s.yaw),cs=Math.cos(s.yaw);
  const forward=x*sn+y*cs,right=x*cs-y*sn;
  const keys:string[]=[];
  if(Math.abs(forward)>.55) keys.push(forward>0?"key_w":"key_s");
  if(Math.abs(right)>.55) keys.push(right>0?"key_d":"key_a");
  if(Math.abs(turn)>.12) keys.push(turn>0?"arrow_right":"arrow_left");
  return keys;
}

export function describeWorld(d:Design){
  const names=d.motifs.map(m=>m.name).join(", ").slice(0,130);
  return "A smooth drone flight through "+names+". Keep the initial camera, skyline and layout. "+
    "Layered terrain, locally distinct materials and weathered architectural details. "+
    (d.cover>.2?"Wind in the trees, fine branches and patches of wild grass. ":"")+
    (d.water>0?"Ripples and changing reflections along the shore. ":"")+
    "No overlays. Preserve the identity of the place on turns.";
}

function reference(source:HTMLCanvasElement){
  const frame=document.createElement("canvas");
  frame.width=640;frame.height=360;
  const ctx=frame.getContext("2d");
  if(!ctx || !source.width || !source.height) throw Error("capture");
  const scale=Math.min(source.width/640,source.height/360);
  const w=640*scale,h=360*scale;
  ctx.drawImage(source,(source.width-w)/2,(source.height-h)/2,w,h,0,0,640,360);
  return frame.toDataURL("image/jpeg",.87).split(",")[1];
}

// Average a small strip, trimming very dark and blown-out highlights.
export function swatch(bytes:Uint8ClampedArray,category?:"leaf"|"wood"){
  let r=0,g=0,b=0,n=0;
  for(let i=0;i<bytes.length;i+=4){
    const light=bytes[i]+bytes[i+1]+bytes[i+2];
    if(bytes[i+3]<255 || light<90 || light>720) continue;
    // Reject low-chroma pixels. Keep soil and leaves out of one another's
    // colour estimates, and skip uncertain regions instead of painting them grey.
    const red=bytes[i],green=bytes[i+1],blue=bytes[i+2];
    if(category==="leaf" && (green<red+8 || green<blue+16)) continue;
    if(category==="wood" && (red<green+13 || green<blue+12 || green<red*.46)) continue;
    r+=red;g+=green;b+=blue;n++;
  }
  if(!n || (category && n*4<.035*bytes.length)) return;
  return "#"+[r,g,b].map(v=>Math.round(v/n).toString(16).padStart(2,"0")).join("");
}

export class Genie {
  screen:HTMLCanvasElement|null=null;
  state:"off"|"opening"|"live"|"ended"|"interrupted"|"error"="off";
  private prompt="";
  private socket?:WebSocket;
  private timeout=0;
  private yaw=0;
  private stamp=0;
  private held="[]";
  private readonly queue:Blob[]=[];
  private playing=false;
  private closed?:"ended"|"error";
  private timer=0;
  private nextFrame=0;
  private lastPacket=0;
  private spacing=1000/24;
  private frames=0;
  private lastVideo=0;
  get delayed(){return this.state==="live" && performance.now()-this.lastVideo>800;}
  private readonly hide=()=>{if(document.hidden)this.stop();};

  get running(){return this.state==="opening" || this.state==="live";}
  start(text:string){
    if(this.running || !text.trim() || text.length>480 || document.hidden) return;
    this.frames=0;this.held="[]";this.stamp=0;
    this.state="opening";this.prompt=text.trim();
    this.screen?.getContext("2d")?.clearRect(0,0,640,360);
    document.addEventListener("visibilitychange",this.hide);
    this.timeout=window.setTimeout(()=>this.stop("error"),55000);
  }
  private video(msg:Blob,ws:WebSocket){
    if(ws!==this.socket || this.closed) return;
    if(!(msg instanceof Blob) || msg.size>3000000){this.stop("error");return;}
    // Absorb small bursts without replaying old camera moves after a stall.
    const now=performance.now();
    // Average inter-arrival time, including bursts after network stalls.
    if(this.lastPacket) this.spacing=.92*this.spacing+.08*Math.min(500,now-this.lastPacket);
    this.lastPacket=now;
    if(this.queue.length>=9) this.queue.shift();
    this.queue.push(msg);
    if(!this.playing) void this.present(ws);
  }
  private async present(ws:WebSocket){
    if(ws!==this.socket) return;
    const msg=this.queue.shift();
    if(!msg){
      this.playing=false;
      if(this.closed) this.stop(this.frames?this.closed:"error");
      return;
    }
    this.playing=true;
    try{
      const frame=await createImageBitmap(msg);
      try{
        if(ws!==this.socket) return;
        if(frame.width>1920 || frame.height>1080 || frame.width*9!==frame.height*16) throw Error("frame");
        this.screen?.getContext("2d")?.drawImage(frame,0,0,640,360);
        this.frames++;this.lastVideo=performance.now();this.state="live";
        const pending=this.queue.length;
        const cadence=Math.min(89,Math.max(1000/24,this.spacing));
        // Build a small cushion on jittery connections. At end of stream
        // play out at the original cadence and release all decoded frames.
        const interval=this.closed?1000/24:Math.max(1000/30,cadence*(1.13-.061*pending));
        this.nextFrame=Math.max(this.lastVideo+interval*.78,this.nextFrame+interval);
        this.timer=window.setTimeout(()=>void this.present(ws),this.nextFrame-this.lastVideo);
      }finally{frame.close();}
    }catch{if(ws===this.socket)this.stop("error");}
  }
  // Called immediately after rendering the local view, before photo capture.
  update(s:State,source:HTMLCanvasElement,allowed:boolean){
    if(!this.running) return;
    if(!allowed || document.hidden || !s.armed || s.crash || s.paused){this.stop();return;}
    if(!this.socket){
      try{
        const image=reference(source);
        const ws=this.socket=new WebSocket("ws://127.0.0.1:17488/world");
        ws.onopen=()=>{
          if(this.socket!==ws) return;
          ws.send(JSON.stringify({prompt:this.prompt,image,seconds:10}));
          this.prompt="";
        };
        ws.onmessage=e=>void this.video(e.data,ws);
        ws.onerror=()=>this.stop("error");
        ws.onclose=e=>{
          if(ws!==this.socket) return;
          this.closed=e.code===1000?"ended":"error";
          if(!this.playing) this.stop(this.frames?this.closed:"error");
        };
      }catch{this.stop("error");}
      return;
    }
    const now=performance.now();
    if(this.state!=="live" || this.socket.readyState!==1 || now-this.stamp<100) return;
    const diff=s.yaw-this.yaw;
    const rate=this.stamp?Math.atan2(Math.sin(diff),Math.cos(diff))*1000/(now-this.stamp):0;
    this.stamp=now;this.yaw=s.yaw;
    const keys=JSON.stringify(direction(s,rate));
    if(keys!==this.held){this.socket.send(keys);this.held=keys;}
  }
  palette(){
    if(!this.frames || !this.screen) return;
    const ctx=this.screen.getContext("2d");
    if(!ctx) return;
    const sky=swatch(ctx.getImageData(40,12,560,55).data);
    const land=swatch(ctx.getImageData(40,255,560,85).data);
    const middle=ctx.getImageData(0,82,640,205).data;
    const foliage=swatch(middle,"leaf");
    const timber=swatch(middle,"wood");
    return sky && land?{sky,land,...(foliage?{foliage}:{}),...(timber?{timber}:{})}:undefined;
  }
  stop(end:"off"|"ended"|"error"="off"){
    window.clearTimeout(this.timeout);window.clearTimeout(this.timer);
    this.queue.length=0;this.playing=false;this.closed=undefined;this.nextFrame=0;
    this.lastPacket=0;this.spacing=1000/24;
    document.removeEventListener("visibilitychange",this.hide);
    const ws=this.socket;
    this.socket=undefined;this.state=end;this.prompt="";
    if(ws){
      ws.onopen=ws.onmessage=ws.onerror=ws.onclose=null;
      if(ws.readyState===1) {try{ws.send("stop");}catch{/* closing */}}
      ws.close();
    }
    if(end==="error" && this.frames) this.state="interrupted";
    if(end==="off" || this.state==="error") this.screen?.getContext("2d")?.clearRect(0,0,640,360);
  }
}
