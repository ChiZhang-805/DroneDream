import biology from "../models/nature.json";

export type Tree=keyof typeof biology.trees;
export type Herd={species:"horse"|"cow"; action:"stand"|"graze"|"walk"|"trot"};
const flora:[Tree,RegExp][]=[
  ["pine",/欧洲赤松|松树|松林|赤松|\b(?:scots )?pines?\b/gi],
  ["spruce",/云杉林?|挪威云杉|\bspruces?\b/gi],
  ["birch",/白桦林?|桦树|桦林|\b(?:silver )?birch(?:es)?\b/gi],
  ["beech",/山毛榉林?|水青冈林?|\bbeech(?:es)?\b/gi],
  ["oak",/橡树林?|栎树(?:林)?|栎林|\boaks?\b/gi],
  ["maple",/槭树|枫树|枫林|\bmaples?\b/gi],
];
export const conifer=(tree:Tree)=>tree==="pine" || tree==="spruce";
export function vegetation(value:unknown):value is Tree[]{
  return Array.isArray(value) && value.length>0 && value.length<=flora.length &&
    new Set(value).size===value.length && value.every(k=>typeof k==="string" && Object.hasOwn(biology.trees,k));
}
export function animals(value:unknown):value is Herd[]{
  return Array.isArray(value) && value.length>0 && value.length<=4 &&
    value.every(a=>a && (a.species==="cow" || a.species==="horse") &&
      ["stand","walk","graze","trot"].includes(a.action));
}

// Resolve subjects before the generic sculpture parser, one clause at a time.
// Explicit effigies, toys and fantasy mounts still use the original solid path.
export function organisms(input:string){
  const trees:Tree[]=[],herd:Herd[]=[];
  // Carry exclusions across lists, but end them at a contrast or sentence.
  let excluded=false;
  const join=/^(?:、|和|与|或|以及|\b(?:and|or|nor)\b)$/i;
  const words=input.split(/([，。、,;；.!?！？]|\b(?:and|or|nor|while|but|beside|with)\b|但是|不过|旁边|和|与|以及|或)/i).map(clause=>{
    if(join.test(clause))return clause;
    if(/^(?:[，。,;；.!?！？]|但是|不过|旁边|while|but|beside|with)$/i.test(clause)){
      excluded=false;
      return clause;
    }
    const negative=/不要(?:有|出现)?|没有|别放|不含|\b(?:no|without|exclude|avoid)\b/i;
    const inherited=excluded;
    excluded=inherited || negative.test(clause);
    for(const [kind,re] of flora){
      clause=clause.replace(re,(_,i:number)=>{
        if(inherited || negative.test(clause.slice(0,i)))return "";
        if(!trees.includes(kind))trees.push(kind);
        return /[a-z]/i.test(_)?"forest":"树林";
      });
    }
    if(/雕塑|雕像|木马|飞马|海马|旋转木|玩具|机械|铜马|石马|木制|木头|statue|sculpture|wooden|carousel|toy\b|pegasus|robot/i.test(clause))return clause;
    const animal=/(?:一群|几匹|[一两二三四1-4]匹)(?:白|黑|骏|野)?马|(?:一群|几头|[一两二三四1-4]头)(?:奶|黄)?牛|(?:骏|白|黑|野|小)马(?!路|桶|车|达|克|甲|蜂)|马群|奶牛|牛群|黄牛|(?<!斑|河|海|旋转木|天|驸|特洛伊)马(?=在|正|吃草|奔|跑|走|$)|(?<!蜗|犀|水|牦|野|海|斗|麝)牛(?=在|正|吃草|奔|跑|走|$)|\b(?:(?:one|two|three|four|[1-4])\s+(?:(?:grazing|trotting|walking|standing|running)\s+)?)?(?:horses?|mares?|cows?|cattle)\b/gi;
    if(!clause.match(animal))return clause;
    const action=/吃草|低头|啃草|graz/i.test(clause)?"graze":
      /小跑|奔|跑|trott?|running|run\b/i.test(clause)?"trot":
      /站立|站着|静止|休息|standing|still/i.test(clause)?"stand":"walk";
    const scene=clause.replace(animal,(name:string,i:number)=>{
      if(!inherited && !negative.test(clause.slice(0,i))){
        const species=/牛|cows?|cattle/i.test(name)?"cow":"horse";
        const count=/四|4|four/i.test(name)?4:/三|3|three/i.test(name)?3:/群|几|两|二|2|two|horses|mares|cows|cattle/i.test(name)?2:1;
        for(let n=0;n<count && herd.length<4;n++)herd.push({species,action});
      }
      return "";
    });
    return scene.replace(/正在|有一群|一群|低头|吃草|啃草|缓慢|漫步|散步|行走|奔跑|小跑|跑步|奔腾|站立|站着|休息|静止|走路|[一只匹头有跑走]|(?:正在)?在(?=$)|\b(?:herd|grazing|grazes?|trotting|trots?|walking|walks?|running|runs?|standing|still|are|is)\b/gi,"");
  }).join("");
  return {trees,herd,words};
}

// A stable low-rank draw per stand. Sagittal taper and asymmetric branches
// use the same latent values as the placement and collision envelopes.
export function anatomy(tree:Tree,seed:number) {
  const {mean,modes}=biology.trees[tree];
  const a=((seed&255)/127.5-1)*1.12,b=(((seed>>>8)&255)/127.5-1)*1.12;
  const at=(i:number)=>mean[i]+a*modes[0][i]+b*modes[1][i];
  return {
    width:Math.min(.87,Math.max(.19,at(0))),
    stem:Math.min(.63,Math.max(.08,at(1))),
    radius(angle:number,level:number){
      const x=angle*4/Math.PI,u=Math.floor(x),y=Math.min(8,Math.max(0,level*9-.5)),v=Math.floor(y);
      const row=(j:number)=>at(2+8*j+(u&7))*(1-x+u)+at(2+8*j+((u+1)&7))*(x-u);
      const r=row(v)*(1-y+v)+row(Math.min(8,v+1))*(y-v);
      return Math.min(.477,Math.max(.073,r*.475));
    }
  };
}
