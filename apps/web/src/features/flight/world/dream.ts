import * as T from "three";
import {horizon} from "../view/horizon";
import { address, type Recipe } from "./mind";
import { point, type Actor, type Field, type Place } from "./space";
import type { World } from "../control/pilot";

// Scene recipes are deterministic. Render batches and the collision envelope
// are built together in metres. No prompts, external assets or scripts in saves.
export function build(r:Recipe) {
  if(r.design) return horizon(address(r),{seed:r.seed,design:r.design,density:r.density});
  let seed=r.seed;
  const random=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
  const inside=r.kind==="class" || r.kind==="room";
  const side=inside?40:400;
  const field:Field={ceiling:inside?11.8:110,x:-side/2,y:-side/2,w:side,h:side,cells:new Float32Array(side*side)};
  const scene=new T.Group(), obstacles:T.Mesh[]=[],places:Place[]=[], actors:Actor[]=[];
  const world:World={map:address(r),home:point(0,inside?-12:0),field,places,actors,indoor:inside};
  const shapes={
    bloom:new T.IcosahedronGeometry(.5,0),water:new T.CylinderGeometry(.5,.5,1,80), grass:new T.ConeGeometry(.5,1,4),
    ridge:new T.DodecahedronGeometry(.5,1),gable:new T.CylinderGeometry(1,1,1,3),
    crops:new T.BoxGeometry(), furniture:new T.BoxGeometry(),stem:new T.CylinderGeometry(.3,.5,1,4),
    box:new T.BoxGeometry(), glass:new T.BoxGeometry(), pane:new T.BoxGeometry(), slab:new T.BoxGeometry(),
    trunk:new T.CylinderGeometry(.32,.5,1,9), crown:new T.DodecahedronGeometry(.5,1),
    spire:new T.ConeGeometry(.5,1,10), leaf:new T.ConeGeometry(.5,1,9),
    round:new T.CylinderGeometry(.5,.5,1,16), dot:new T.IcosahedronGeometry(.5,1),
  };
  type Shape=keyof typeof shapes;
  type Batch={shape:Shape; x:number;y:number;z:number;w:number;d:number;h:number;color:number;detail:boolean};
  const batches=new Map<Shape,Batch[]>();
  function solid(x:number,y:number,w:number,d:number,h:number) {
    const left=Math.max(0,Math.floor(x-w/2)-field.x),right=Math.min(side,Math.ceil(x+w/2)-field.x);
    const top=Math.min(side,Math.ceil(y+d/2)-field.y);
    for(let j=Math.max(0,Math.floor(y-d/2)-field.y);j<top;j++)
      for(let i=left;i<right;i++) field.cells[j*side+i]=Math.max(field.cells[j*side+i],h);
  }
  function add(x:number,y:number,z:number,w:number,d:number,h:number,color:number,shape:Shape="box",detail=false) {
    if(!batches.has(shape)) batches.set(shape,[]);
    batches.get(shape)!.push({shape,x,y,z,w,d,h,color,detail});
    if(z+h>.22 && shape!=="slab" && shape!=="dot" && shape!=="ridge" && shape!=="grass" && shape!=="bloom" && shape!=="stem" && (!inside || z<12.88)) solid(x,y,w,d,z+h);
  }
  const choose=(a:number[])=>a[Math.floor(random()*a.length)];
  const palette={
    natural:[0xd9c4a0,0xe3dfce,0xb47156,0x889996,0xb7c6ca],
    pastel:[0xffbdc9,0xe8dbff,0xc1eceb,0xffdeb2,0xf6c4e3],
    anime:[0xffedd1,0xffc675,0x81c2e0,0xe27c66,0xf1ede5],
    neon:[0x20213b,0x284051,0x563262,0x444763,0x553544],
  }[r.style];
  const glass=r.style==="neon"?0x50cdec:0x456778;
  const trees=r.style==="pastel"?[0xfdaed1,0xef8db3,0xab98d9]:r.style==="anime"?[0x6abd74,0x87cb76,0xc3dc75]:[0x588357,0x395f53,0x698744,0x7a9552];
  const place=(x:number,y:number,z:number,en:string,name:string,distance:number)=>places.push({x,y,z,en,name,distance});
  function tree(x:number,y:number,scale:number) {
    const tone=choose(trees);
    add(x,y,0,.43*scale,.43*scale,4*scale,0x664736,"trunk");
    if(random()<.38) for(let j=0;j<3;j++)
      add(x,y,(1.7+1.5*j)*scale,(4-j)*scale,(4-j)*scale,3.7*scale,tone,"leaf");
    else for(let j=0;j<4;j++) {
      const a=j*2.4;
      add(x+Math.cos(a)*scale,y+Math.sin(a)*scale,(2.4+random()*1.3)*scale,3.3*scale,3*scale,3.5*scale,
        j===0?choose(trees):tone,"crown");
    }
  }
  function house(x:number,y:number,w:number,floors:number,tower=false) {
    const wall=choose(palette),roof=choose([0x5e6376,0x996055,0x5d8390]),h=floors*3.4;
    add(x,y,0,w,w,h,wall);
    add(x,y,h,w+.6,w+.6,.34,roof);
    if(tower) {
      for(const i of [-1,1]) for(const j of [-1,1]) {
        add(x+i*w/2,y+j*w/2,0,4,4,h+3,wall,"round");
        add(x+i*w/2,y+j*w/2,h+3,5,5,8,roof,"spire");
      }
      add(x,y,h+.34,w,w,h*.7,roof,"spire");
    } else if(floors<=2) {
      add(x,y,h+.34,w+.4,w+.4,2.8,roof,"gable");
      add(x+w*.28,y,h+.34,1,1,3,wall);
    } else {
      add(x+w*.18,y,h+.34,w*.35,w*.3,1.8,0x65737c);
      for(let i=0;i<3;i++) add(x-w*.28,y+(i-1)*2,h+.34,1.5,1.5,.65,0x99a4ac,"round",true);
    }
    for(const sign of [-1,1]) for(const axis of [0,1]) {
      const edge=sign*(w/2+.05),count=Math.floor(w/3);
      for(let row=0;row<floors;row++) for(let i=0;i<count;i++) {
        const u=(i+.5-count/2)*w/count;
        const door=!row && !axis && i===Math.floor(count/2);
        const z=door?0:row*3.4+.83;
        add(x+(axis?edge:u),y+(axis?u:edge),z,axis?.12:1.72,axis?1.72:.12,door?2.6:1.84,door?0x624a42:glass,door?"box":"glass");
        if(!door) add(x+(axis?edge:u),y+(axis?u:edge),z-.11,axis?.42:2,axis?2:.42,.11,0xe4daca,"box",true);
      }
    }
  }
  const road=(x:number,y:number,w:number,d:number)=>add(x,y,w===400?.014:.01,w,d,.02,0x606973,"slab");
  const ponds:{x:number;y:number;w:number;d:number}[]=[];
  if(inside) {
    add(0,0,-.16,40,40,.08,0x6d5142,"slab");
    for(let row=-20;row<20;row++) for(let i=-4;i<4;i++)
      add(i*5+2.5,row+.5,-.06,4.99,.99,.06,choose([0xba9069,0xc49b77,0xc19b79]),"slab");
    for(const k of [-1,1]) {
      add(0,k*19,0,40,1,13,0xe1dfd4);
      add(k*19,0,0,1,38,13,0xe6e3da);
      for(let i=-3;i<=3;i++) {
        add(k*18.4,i*5,2,.25,3.8,6,0xeef7ff,"pane");
        for(const j of [-1,0,1]) add(k*18.24,i*5+j*1.9,2,.1,.085,6,0x43535f,"box");
        for(const z of [2,6.3,8]) add(k*18.24,i*5,z,.11,3.86,.09,0x43535f,"box");
        add(k*18.16,i*5,1.87,.48,4.05,.14,0xf1e5d3);
      }
    }
    add(0,0,13,40,40,.15,0xd4d5cd,"slab");
    for(let i=-2;i<=2;i++) for(let j=-2;j<=2;j++) add(i*6,j*6,12.88,3,.7,.11,0xfff4da,"glass");
    if(r.kind==="class" && r.layers?.includes("desks")) {
      // A pair of students share a desk. All dimensions use the same metres
      // as the people and airframe. Use a plain finish rather than masonry.
      const part=(x:number,y:number,z:number,w:number,d:number,h:number,c:number)=>
        add(x,y,z,w,d,h,c,"furniture");
      const frame=0x36434b,oak=0xc99361,seat=0x365869;
      const board=17.96;
      part(0,board,1.05,11,.14,2.26,0x234b42);
      for(const z of [.98,3.31])part(0,board,z,11.16,.24,.07,frame);
      for(const x of [-5.54,0,5.54])part(x,board,1.05,.08,.16,2.26,frame);
      part(0,board-.13,.95,11,.3,.04,0xb0b4b2);
      for(const x of [-4.35,1.2,3.52])part(x,board-.2,.99,.14,.025,.024,0xede9d6);
      for(const sign of [-1,1]) {
        // Continuous central and side aisles. Leave a cross aisle between
        // the two banks of seats and open space for the instructor.
        for(let col=0;col<6;col++)for(let row=0;row<9;row++) {
          const x=sign*(3.6+col*2.04+(col>=3?1.54:0)),y=-8.4+2.1*row+(row>=5?1.32:0);
          part(x,y,.715,1.62,.64,.045,oak);
          part(x,y+.27,.41,1.48,.04,.3,0xaf794e);
          for(const side of [-1,1]){
            const support=x+side*.73,cx=x+side*.402,cy=y-.65;
            part(support,y,0,.06,.55,.045,frame);
            part(support,y,.045,.055,.09,.67,frame);
            part(cx,cy,.423,.445,.425,.042,seat);
            part(cx,cy-.205,.568,.445,.036,.28,seat);
            for(const dx of [-.18,.18]){
              part(cx+dx,cy-.18,0,.03,.03,.76,frame);
              part(cx+dx,cy+.18,0,.03,.03,.423,frame);
            }
            if(random()<.34){
              part(cx,y,.76,.31,.235,.02,choose(palette));
              part(cx,y,.78,.3,.223,.004,0xf8efda);
            }
          }
        }
      }
      part(-3.4,14,0,1.03,.63,1.02,0x955f3e);
      part(-3.4,14,1.02,1.19,.75,.06,oak);
      place(0,board,2.2,"Chalkboard","黑板",9);
    } else if(r.kind==="class") {
      add(0,18,2,19,.45,5,0x235448);
      for(let j=0;j<3;j++) for(let k=0;k<6;k++)
        add(-6+k*2.2,17.75,3.4+j,random()*1.5+.6,.06,.065,0xece6da);
      if(!r.layers?.includes("empty"))for(let i=-3;i<=3;i++) if(i) for(let j=-2;j<=2;j++) {
        const x=i*4.3,y=j*4;
        add(x,y,1.02,2.8,1.42,.14,0xcd8e59);
        for(const k of [-1,1]) add(x+k*1.21,y,0,.12,1.2,1.02,0x394654);
        add(x,y-1.45,0,1.4,1,.62,choose(palette));
        add(x,y-1.98,.62,1.4,.13,.83,0x40556a);
      }
      place(0,18,4.4,"Chalkboard","黑板",10);
    } else if(r.layers?.includes("bed")){
      // Keep a clear approach to both sides of the bed, with the headboard
      // against the back wall and the aisle towards the launch point.
      add(0,11.8,0,10,12,.96,0x724534);
      add(0,18.05,0,10.6,.82,3.95,0x7c5946);
      add(0,11.8,.96,9.8,11.95,.74,0xf6edde);
      add(0,10,1.7,9.8,8.35,.46,0x528993);
      for(const sign of [-1,1]){
        add(sign*2.42,16,1.7,4.25,2.45,.67,0xfff3db);
        add(sign*7.4,16,0,3,3.1,2,0x804e31);
        add(sign*7.4,16,2,.19,.19,1.3,0xb09361,"round");
        add(sign*7.4,16,3.3,1.58,1.58,1.4,0xffdfa6,"round");
      }
      place(0,11,2,"Bed","床",12);
    } else if(!r.layers?.includes("empty")){
      add(0,11,0,14,4,1.28,choose(palette));
      add(0,12.85,1.28,14,.68,2,0x547481);
      for(let i=-2;i<=2;i++) add(i*2.7,11,1.28,2.61,3,.58,0x7897a0);
      add(0,3,0,7,3,1.1,0x986549);
      place(0,11,2,"Sofa","沙发",12);
    }
    place(18,0,5,"Window","长窗",10);
  } else {
    const urban=r.kind==="city",forest=r.kind==="forest",farm=r.kind==="fields",fairy=r.kind==="fairy";
    add(0,0,-.15,400,400,.15,urban?0x909698:r.style==="pastel"?0x98c6a5:0x759852,"slab");
    for(let i=-3;i<=3;i++) {
      if(!urban && i) continue;
      road(i*52,0,urban?11:5,400);
      if(!forest) road(0,i*52,400,urban?10:5);
      if(urban) for(let j=-24;j<=24;j++) {
        add(i*52,j*8,.032,.12,3,.008,0xfff5c4,"slab");
        add(j*8,i*52,.034,3,.12,.008,0xfff5c4,"slab");
      }
    }
    if(forest) ponds.push({x:-55,y:48,w:42,d:39});
    if(forest) {
      add(-55,48,.01,84,78,.04,0x468f9d,"water");
      place(-55,48,.1,"Lake","林间湖",39);
    }
    if(fairy) {
      house(0,72,22,5,true);
      place(0,72,12,"Palace","星月城堡",32);
      for(let i=0;i<50;i++) {
        const a=i*2.4;
        add(Math.sin(a)*32,72+Math.cos(a)*32,3+random()*14,.45,.45,.45,0xffcf79,"dot");
      }
    }
    for(let i=-3;i<3;i++) for(let j=-3;j<3;j++) {
      const x=52*i+26,y=52*j+26;
      if(forest && x<0 && x>-115 && y>0 && y<115) continue;
      // Reserve entire blocks before construction. Generated tools cannot
      // overwrite a road, an existing building, the launch pad or a walker.
      const slots=["0,0","-1,-1","0,-1","1,0","-2,-1"];
      const layer=r.layers?.[slots.indexOf(i+","+j)];
      if(layer) {
        if(layer==="palace") {
          house(x,y,17,4,true);
          place(x,y,11,"Citadel","城堡",22);
        } else if(layer==="tower") {
          add(x,y,0,9,9,26,choose(palette),"round");
          for(let k=1;k<=5;k++) add(x,y,k*4,9.5,9.5,.5,glass,"round");
          add(x,y,26,11,11,10,choose(palette),"spire");
          place(x,y,20,"Spire","高塔",17);
        } else if(layer==="pond") {
          add(x,y,.02,36,32,.035,0x549eac,"water");
          ponds.push({x,y,w:18,d:16});
          place(x,y,.1,"Pond","池塘",18);
        } else if(layer==="orchard") {
          for(let k=0;k<36;k++) tree(x+(k%6-2.5)*6+random(),y+(Math.floor(k/6)-2.5)*6+random(),.7+random()*.6);
          place(x,y,10,"Grove","林地",23);
        } else {
          for(let k=0;k<1200;k++) {
            const dx=(random()-.5)*35,dy=(random()-.5)*34;
            add(x+dx,y+dy,0,.035,.035,.24,0x588357,"stem",true);
            add(x+dx,y+dy,.15,.32,.32,.29,choose([0xffb8c4,0xffe27a,0xf5f9fe]),"bloom");
          }
          place(x,y,.6,"Flowers","花海",18);
        }
        continue;
      }
      if(farm && (i!==0 || j!==0)) {
        const crop=choose([0xcab75a,0x9da644,0xd2a453,0x84a34b]);
        for(let k=-12;k<=12;k++) add(x+k*1.85,y,0,1.55,46,.56+random()*.23,crop,"crops");
      } else if(urban || (i===0 && !j) || random()<(forest?.05:.17*r.density)) {
        const floors=urban?3+Math.floor(random()*12):1+Math.floor(random()*2);
        const size=urban?18+random()*11:11+random()*5;
        house(x,y,size,floors);
        if((Math.abs(x)<56 && Math.abs(y)<56) || places.length<3)
          place(x,y,floors*2.35,"House "+(i+4)+"-"+(j+4),"小楼"+(i+4)+"区"+(j+4)+"号",size*.84+8);
      }
      for(let k=0;k<(farm?1:forest?7*r.density:2*r.density);k++) {
        const tx=x+(random()-.5)*37,ty=y+(random()-.5)*37;
        if(Math.max(Math.abs(tx-x),Math.abs(ty-y))<16) continue;
        if(fairy && Math.abs(tx)<18 && Math.abs(ty-72)<18) continue;
        if(field.cells[Math.floor(ty+200)*400+Math.floor(tx+200)]>.1) continue;
        tree(tx,ty,.68+random()*.91);
      }
    }
    place(0,-32,.2,"South path","南侧小路",12);
  }
  if(!inside) {
    // Beyond the navigable extent a continuous apron and distant hills
    // hide the hard map edge without inventing reachable destinations.
    add(0,0,-.42,1800,1800,.2,0x667e57,"slab");
    for(let i=0;i<58;i++) {
      const a=i*Math.PI/29,d=385+random()*80;
      add(Math.sin(a)*d,Math.cos(a)*d,-75,145+random()*80,135+random()*70,125+random()*130,
        choose([0x748686,0x798685,0x78918a,0x697f76]),"ridge");
    }
    if(r.kind!=="city") for(let i=0;i<5000;i++) {
      const x=(random()-.5)*240,y=(random()-.5)*240;
      if(Math.abs(x)<3 || Math.abs(y)<3 || field.cells[Math.floor(y+200)*400+Math.floor(x+200)]>.1 ||
        ponds.some(p=>Math.hypot((x-p.x)/p.w,(y-p.y)/p.d)<1.025)) continue;
      add(x,y,0,.13,.18,.13+random()*.24,choose(trees),"grass",true);
    }
  }
  const count=inside?(r.layers?.includes("vacant")?0:1):r.density*3;
  for(let i=0;i<count;i++) {
    const x=inside?1.3:(i%2?1.4:-1.4),y=inside?-5:i*16+8+(r.kind==="fairy" && i>=3?34:0);
    actors.push({from:point(x,y),to:point(x,y+(inside?5:14)),speed:.77+random()*.61,kind:i%2?2:0,radius:.37,size:1.8});
  }
  for(const [shape,items] of batches) {
    const material=r.style==="anime" ? new T.MeshToonMaterial():new T.MeshStandardMaterial({roughness:shape==="glass"?.19:.86});
    const time={value:0},day={value:1},precipitation={value:0};
    material.customProgramCacheKey=()=>"dream-"+shape;
    material.onBeforeCompile=shader=>{
      shader.uniforms.flightTime=time;
      const sway=["leaf","crown","grass"].includes(shape)
        ? "transformed.x += 0.019 * sin(flightTime * 1.4 + spot.x * 1.2 + spot.z) * (position.y + 0.5);" :
        shape==="dot" ? "transformed.y += sin(flightTime * 1.6 + spot.x) * 1.8;":"";
      shader.vertexShader="uniform float flightTime; varying vec3 spot;\n"+shader.vertexShader.replace(
        "#include <begin_vertex>", "#include <begin_vertex>\nspot = (instanceMatrix * vec4(position, 1.0)).xyz;\n"+sway);
      const paint=shape==="water" ? `
        float ripple=sin(4.1*spot.x+flightTime+sin(spot.z*2.0))*cos(2.7*spot.z+flightTime*.68);
        diffuseColor.rgb+=vec3(.11,.17,.18)*smoothstep(.50,.96,ripple);
      `:shape==="crops" ? `
      float stalk=sin(spot.x*34.+.13*sin(spot.z*4.+flightTime));
      diffuseColor.rgb*=1.+.12*stalk*(1.-smoothstep(4.,25.,length(vViewPosition)));
    `:shape==="slab" ? `
        vec2 tile=spot.xz*1.6;
        float distanceFade=1.-smoothstep(15.,75.,length(vViewPosition));
        float grain=fract(sin(dot(floor(tile*28.),vec2(89.81,14.31)))*634.3);
        diffuseColor.rgb*=1.+(grain-.5)*.11*distanceFade;
      `:shape==="box" ? `
        vec2 brick=vec2((spot.x+spot.z)*2.4,spot.y*5.);
        brick.x+=.5*mod(floor(brick.y),2.);
        vec2 seam=abs(fract(brick+.5)-.5);
        float line=1.-smoothstep(.015,.04+fwidth(brick.y),min(seam.x,seam.y));
        diffuseColor.rgb*=1.-.13*line*(1.-smoothstep(8.,31.,length(vViewPosition)));
      `:"";
      shader.fragmentShader="uniform float flightTime; varying vec3 spot;\n"+shader.fragmentShader.replace(
        "#include <color_fragment>", "#include <color_fragment>\n"+paint);
      if(shape==="pane") {
        // Window-only background, anchored to the glass. Weather changes the
        // view through the window without particles or wind inside the room.
        shader.uniforms.outdoorLight=day;
        shader.uniforms.precipitation=precipitation;
        shader.fragmentShader="uniform float outdoorLight, precipitation;\n"+shader.fragmentShader.replace(
          "#include <emissivemap_fragment>",`
          #include <emissivemap_fragment>
          vec3 ray=normalize(spot-cameraPosition);
          float ridge=0.07*sin(ray.z*7.)+.02*sin(ray.z*21.)-.05;
          vec3 skyTint=mix(vec3(.86,.88,.92),vec3(.22,.53,.83),smoothstep(.0,.85,ray.y));
          vec3 outside=mix(vec3(.11,.25,.16),skyTint,smoothstep(ridge-.01,ridge+.01,ray.y));
          outside=mix(vec3(.012,.021,.06),outside,outdoorLight);
          if(precipitation>0.){
            bool flake=precipitation>1.5;
            vec2 rain=vec2(spot.z,spot.y)*vec2(6.,flake?5.:1.8);
            rain.y+=flightTime*(flake?2.6:8.);
            rain.x+=flake?.5*sin(flightTime+spot.y):.26*spot.y;
            vec2 cell=floor(rain);
            float rnd=fract(sin(dot(cell,vec2(27.1,91.7)))*7345.);
            vec2 gap=fract(rain)-vec2(.15+.7*rnd,.5);
            gap.x*=flake?1.:4.;
            float drop=(1.-smoothstep(.025,.14+fwidth(rain.x),length(gap)))*step(.56,rnd);
            outside=mix(outside,vec3(.9,.94,1.),drop*(flake?.82:.42));
          }
          diffuseColor.rgb*=.045;
          totalEmissiveRadiance+=outside;
        `);
      }
    };
    const mesh=new T.InstancedMesh(shapes[shape],material,items.length);
    mesh.userData.time=time;
    if(shape==="pane") Object.assign(mesh.userData,{day,precipitation});
    const transform=new T.Object3D(),tone=new T.Color();
    items.sort((a,b)=>Number(a.detail)-Number(b.detail));
    items.forEach((b,i)=>{
      if(shape==="gable") {
        // Rotate a triangular prism onto its side. The eaves sit exactly on
        // the wall top and the ridge spans the full depth of the house.
        transform.rotation.x=-Math.PI/2;
        transform.position.set(b.x,b.z+b.h/3,-b.y);
        transform.scale.set(b.w/Math.sqrt(3),b.d,b.h/1.5);
      } else {
        transform.position.set(b.x,b.z+b.h/2,-b.y);
        transform.scale.set(b.w,b.h,b.d);
      }
      transform.updateMatrix();
      mesh.setMatrixAt(i,transform.matrix);
      mesh.setColorAt(i,tone.setHex(b.color));
    });
    mesh.userData.total=items.length;
    mesh.userData.base=items.filter(i=>!i.detail).length;
    mesh.userData.shape=shape;
    mesh.castShadow=!["slab","dot","water","ridge","grass","bloom"].includes(shape);
    mesh.receiveShadow=true;
    scene.add(mesh);
    if(mesh.castShadow) obstacles.push(mesh);
  }
  return {world,view:{scene,obstacles}};
}
