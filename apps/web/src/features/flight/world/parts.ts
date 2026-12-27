import {design,describeShape,finishes,forms,type Design,type Finish,type Part} from "./atlas";
import {tint} from "./art";

// Ask the small, optional device model about parts and relationships.
// It doesn't have to infer metre coordinates or serialize a full landscape.
const partsPrompt=(instruction:string)=>`请把用户点名的主体做成一件完整的三维模型。先原样抄出主体名，用中文给各部分命名。形状、材质、位置必须用以下指定英文单词。只输出 JSON 对象。
只要三个字段：title(主体名，不写时间地点)，subject(英文描述)，pieces 数组。${instruction}
part 部件中文名，shape 从 box 方块，orb 椭球，pod 有机体，drum 竖圆柱，cone 圆锥，flare 喇叭口，arch 弯腿，arm 触手，coil 螺旋，hoop 竖圆环，roof 屋顶中选一个英文单词，
size [宽,深,高] 数字数组，单位米，0.1至20，
on 要连接的已有部件名，第一块填 base，
side 相对该部件的位置 top 上，bottom 下，front 前，back 后，left 左，right 右，both 两侧，ring 环绕，
color 十六进制颜色，material 从 metal，wood，glass，glaze，light，brick，leaf，matte 中选一个。
不要代码或解释，必须忠实还原用户所说的物体。`;
export const partsZh=partsPrompt("第一块是最大主体。拆成5至8个具名部件，写清具体部位而非笼统的“主体”“细节”“底座”。如果是生物先写身体、头部、眼睛、尾巴等，保留各个部位的颜色指令。");
export const objectZh=partsPrompt("先把主体拆成底座、主体和各个标志性细节，至少设计 5 个部件。禁止把一个完整物体当作一个部件。");
export const living=(s:string)=>/动物|生物|鸟|兽|海马|昆虫|羽毛|creature|bird|animal|fish|insect|horse/i.test(s);
export const partsEn=`Model the main requested subject faithfully as one connected sculpture. Only return JSON.
Keys: title (short subject name), subject (English appearance description), pieces (4 to 8 distinct connected parts of the same subject).
Each piece is a JSON object with fields:
"part": short meaningful English name,
"shape": one of box, orb, pod (organic), drum (vertical cylinder), cone, taper, flare (trumpet bell), arch (bent leg), arm (curled limb), hoop (open ring), coil (spiral), roof,
"size": [width,depth,height] in metres (each 0.1 to 20),
"on": earlier part name to attach to, or base for first part,
"side": top, bottom, left, right, front, back, both (mirrored pair) or ring (circular repetition),
"color": hex RGB,
"material": metal, wood, glass, glaze, light, brick, leaf or matte.
Keep the viewer to the front. No markdown.`;

const name=(v:unknown):v is string=>typeof v==="string" && !!v.trim() && v.length<=60;
const materials=new Map<string,Finish>([["brass","metal"],["copper","metal"],["steel","metal"],
  ["ceramic","glaze"],["crystal","glass"],["flower","leaf"],["wooden","wood"]]);

// Static, rigid assemblies on a level floor. Approximate mass from shape
// and material, and test its projection against the convex support polygon.
// OpenStax University Physics I, Table 14.1, g/cm³. Use oak, iron and
// glass as solid proxies. Unknown interiors and decorative finishes have
// no measured mass; these are placement priors, not engineering data.
const density:Partial<Record<Finish,number>>={wood:.71,metal:7.86,glass:2.60,leaf:.12,light:.35,brick:1.8};
export function support(parts:Part[]){
  let total=0,x=0,y=0;
  for(const p of parts){
    const fraction=p[0]==="orb"?Math.PI/6:p[0]==="cone"?Math.PI/12:p[0]==="drum"?Math.PI/4:1;
    const mass=p[4]*p[5]*p[6]*fraction*(density[p[9]??"matte"]??1);
    x+=mass*p[1];y+=mass*p[2];total+=mass;
  }
  if(!(total>0))return {x:0,y:0,stable:false};
  x/=total;y/=total;
  const angles:number[]=[];
  for(const p of parts){
    const [form,u,v,z,w,d]=p;
    if(z>.001)continue;
    const a=(p[8]??0)*Math.PI/180;
    const count=form==="box"?4:form==="drum" || form==="cone"?12:1;
    for(let i=0;i<count;i++){
      const theta=i*2*Math.PI/count;
      const dx=count===4?(i&1?w:-w)/2:count===1?0:w*.5*Math.cos(theta);
      const dy=count===4?(i&2?d:-d)/2:count===1?0:d*.5*Math.sin(theta);
      angles.push(Math.atan2(v+dx*Math.sin(a)+dy*Math.cos(a)-y,u+dx*Math.cos(a)-dy*Math.sin(a)-x));
    }
  }
  // A separating line exists iff all contact points fit in one half-plane.
  angles.sort((a,b)=>a-b);
  const stable=angles.length>=3 && angles.every((a,i)=>(angles[i+1]??angles[0]+Math.PI*2)-a<Math.PI-1e-6);
  return {x,y,stable};
}

function balance(parts:Part[]){
  const {x,y,stable}=support(parts);
  if(stable)return true;
  if(parts.length>=48)return false;
  // Join all original contacts to a low plinth that extends beyond the load.
  const feet=parts.filter(p=>p[3]<=.001);
  const ends=(i:1|2,c:number)=>{
    const lo=Math.min(c,...feet.map(p=>p[i])),hi=Math.max(c,...feet.map(p=>p[i]));
    return [(lo+hi)/2,hi-lo+.84];
  };
  const [u,w]=ends(1,x),[v,d]=ends(2,y);
  for(const p of parts)p[3]=Math.round((p[3]+.18)*1000)/1000;
  parts.push(["box",u,v,0,w,d,.18,"#535760",0,"metal"]);
  return support(parts).stable;
}

// Resolve links in declaration order. References can only point backwards.
// Every piece is seated on the parent's envelope, even for mirrored parts.
// Only the resulting bounded score, never the model's JSON, enters a save.
export function assembleSubject(answer:Record<string,unknown>,words:string,base:Design,subjects?:string[]){
  const {pieces,title,subject}=answer;
  if(!name(title) || answer.next || !Array.isArray(pieces) || pieces.length<2 || pieces.length>12 || answer.asset)return;
  const anchors=new Map<string,Part[]>(),parts:Part[]=[];
  const paint=tint(words.split(/[，,;；]/)[0])[0];
  const organic=living(words);
  const floating=/漂浮|漂在|悬浮|浮空|空中|floating|hovering|airborne/i.test(words);
  let root:Part|undefined;
  for(const piece of pieces){
    if(!piece || !name(piece.part) || !name(piece.shape) || piece.asset || anchors.has(piece.part))return;
    const {part,shape,size,on,material}=piece;
    if(!forms.includes(shape))return;
    const tail=organic && /尾巴|尾部|tail/i.test(part);
    const head=organic && /头部|脑袋|head/i.test(part);
    // Keep singular attachments singular. A mirror that belongs on fins
    // should not silently grow a second tail, or put eyes behind the skull.
    const side=tail && !/多尾|双尾|多条|two tails|forked/i.test(words)?"bottom":
      head && /海马|seahorse/i.test(words)?"top":piece.side;
    if(!Array.isArray(size) || size.length!==3 ||
      !size.every(n=>Number.isFinite(n) && n>=.02 && n<=20))return;
    const eyes=organic && /眼睛|eye/i.test(part);
    const upright=organic && /海马|seahorse/i.test(words);
    // Keep thin appendages subordinate to their supporting body. Preserve
    // the intended aspect of the body instead of stretching it to its tail.
    const w=tail && root?Math.min(size[0],root[4]*1.3):head && root?Math.max(size[0],root[4]*.74):size[0];
    const h=tail && root?Math.min(size[2],root[6]*1.14):head?w:!root && upright?Math.max(size[2],w*1.48):size[2];
    const d=head?w:size[1];
    const accent=tail?tint(words.match(/[^，,。；]{0,10}(?:尾巴|尾部|tail)/i)?.[0]??"")[0]:undefined;
    const color=accent??tint(part)[0]??(eyes?"#12324b":undefined)??(material==="glass" || /主体|身体|body|shell/i.test(part)?paint:undefined)
      ??(typeof piece.color==="string" && /^#[0-9a-f]{6}$/i.test(piece.color)?piece.color:base.accent);
    const finish=finishes.includes(material)?material:materials.get(material)??"matte";
    const form=tail && shape==="coil"?"curl":head?"orb":organic && shape==="box" && /主体|身体|body/i.test(part)?"pod":shape;
    const joined:Part[]=[];
    if(!root){
      if(on!=="base")return;
      root=[form,0,0,0,w,d,h,color,0,finish];
      joined.push(root);
    }else{
      const parents=on==="base"?[root]:anchors.get(on);
      if(!parents || !["top","bottom","left","right","front","back","both","ring"].includes(side))return;
      const count=side==="both"?2:side==="ring"?6:1;
      if(parts.length+count*parents.length>48)return;
      for(const p of parents)for(let k=0;k<count;k++){
        const up=Number(side==="top")-Number(side==="bottom");
        const angle=side==="front"?-90:side==="back"?90:side==="left"?180:360*k/count;
        const turn=angle*Math.PI/180,radial=count>1;
        const reach=radial?w:d;
        const dx=up?0:Math.cos(turn)*.45*(p[4]+w);
        const dy=up?0:Math.sin(turn)*.45*(p[5]+reach);
        const z=p[3]+p[6]*.5-h*.5+up*.47*(p[6]+h);
        joined.push([form,p[1]+dx,p[2]+dy,z,w,d,h,color,radial || side==="left"?angle:0,finish]);
      }
    }
    anchors.set(part,joined);parts.push(...joined);
  }
  // A short snout overlaps the head rather than floating at its extent.
  const skull=anchors.get("头部")?.[0]??anchors.get("head")?.[0];
  if(skull && /海马|seahorse/i.test(words) && !pieces.some(p=>/口鼻|嘴|snout/i.test(p.part))){
    const s=skull[4];
    parts.push(["orb",skull[1],skull[2]-.6*s,skull[3]+s*.18,s*.44,s*1.35,s*.39,skull[7],0,skull[9]]);
  }
  const floor=Math.min(...parts.map(p=>p[3]));
  const extent=Math.max(...parts.map(p=>Math.max(2*Math.abs(p[1])+p[4],2*Math.abs(p[2])+p[5],p[3]+p[6]-floor)));
  const scale=16/extent;
  for(const p of parts){
    p[3]-=floor;
    for(const k of [1,2,3,4,5,6] as const)p[k]=Math.round(p[k]*scale*1000)/1000;
  }
  if(!floating && !organic && !balance(parts))return;
  const description=typeof subject==="string" && subject.trim()?subject.trim().slice(0,240):title;
  const main={name:title,parts,lift:floating?11:0,float:floating?.82:0,spaced:true,hint:describeShape(description+" "+words)};
  // Replace the requested subject alone, preserving secondary landmarks
  // and their sculpting descriptions in the same order.
  const setting=base.motifs.slice(1);
  if(setting.some(m=>m.name===title))return;
  const scene=design({...base,title,motifs:[main,...setting]});
  if(scene && scene.motifs[0].parts.length>1)return {design:scene,subjects:[description,...setting.map((m,i)=>subjects?.[i+1]??m.name)]};
}
