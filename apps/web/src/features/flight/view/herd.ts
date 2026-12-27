import * as T from "three";
import {bytes} from "../models/infer";
import skins from "../models/skin.json";
import biology from "../models/nature.json";
import {moving,type Actor} from "../world/space";
import {sampleGrid} from "../world/terrain";
import {tile,type Atlas} from "../world/atlas";

type Joint=keyof typeof biology.gait.horse.joints;
type Pair=[number,number];

// Reconstruct a continuous sagittal skeleton in units of withers height.
// Only the measured pairs (horse trot, cow walk) are direct gait fits.
// For a different gait retain the animal's proportions and transfer the
// other locomotion cycle as a residual, not its absolute joint positions.
export function skeleton(a:Actor,t:number,offset=0){
  const {species,action}=a.animal!;
  const horse=species==="horse",trotting=action==="trot";
  const body=biology.gait[species].joints;
  const motion=(trotting?biology.gait.horse:biology.gait.cow).joints;
  const height=horse?1.54:1.34;
  const stride=trotting?1.68:1.22;
  const phase=2*Math.PI*(a.speed*t/(height*stride)+offset);
  const basis=[Math.cos(phase),Math.sin(phase),Math.cos(2*phase),Math.sin(2*phase),
    Math.cos(3*phase),Math.sin(3*phase)];
  // Feed in bouts with a smooth lift to scan the surroundings. Derive
  // each animal's timing from simulation time so seeking never changes it.
  const cycle=12+offset*5,elapsed=((t+offset*cycle)%cycle+cycle)%cycle;
  const look=T.MathUtils.smoothstep(elapsed,cycle-4.6,cycle-3.1)*
    (1-T.MathUtils.smoothstep(elapsed,cycle-1.6,cycle));
  const down=action==="graze"?(1-look)*(.989+.011*Math.cos(t*2.8+offset*6)):0;
  function joint(name:Joint,side=1):Pair{
    const coord=(axis:number)=>{
      let v=body[name][axis][0];
      if(a.speed)for(let i=0;i<6;i++){
        v+=motion[name][axis][i+1]*basis[i]*(i%4<2?side:1);
      }
      return v;
    };
    let forward=coord(0),up=coord(1);
    if(name==="poll" || name==="nostril"){
      const nose=name==="nostril";
      forward+=down*((nose?1.052:.99)-forward);
      up+=down*((nose?.085:.44)-up)+.008*Math.sin(t*3+offset);
    }
    if(name.endsWith("hoof")){
      up=a.speed?Math.max(0,up-.025):0;
    }else if(name.endsWith("fetlock") && !a.speed)up-=.033;
    return [forward,up];
  }
  // Estimate mid-stance from the descending zero crossing of the first
  // fore/aft harmonic. The offset between front and hind feet comes from
  // the fitted gait. Pin in world coordinates, including on a turn.
  function stance(fore:boolean,side:number){
    const c=motion[fore?"Fhoof":"Hhoof"][0];
    const centre=Math.atan2(c[2],c[1])+Math.PI/2;
    const delta=phase-centre+(side<0?Math.PI:0);
    const cycles=Math.atan2(Math.sin(delta),Math.cos(delta))/(2*Math.PI);
    const weight=a.speed?1-T.MathUtils.smoothstep(Math.abs(cycles),trotting?.135:.195,trotting?.205:.257):0;
    return {time:a.speed?t-cycles*stride*height/a.speed:t,weight};
  }
  return {joint,height,down,phase,stance};
}

// Rest samples remain in object space, so a coat patch bends with the skin.
// Patterns are pigment, never extra bumps on top of the silhouette.
function coat(horse:boolean,index:number) {
  const material=new T.MeshStandardMaterial({roughness:.78});
  material.customProgramCacheKey=()=>"coat-"+Number(horse);
  material.onBeforeCompile=(shader)=>{
    shader.uniforms.marking={value:index+1};
    shader.vertexShader="varying vec3 hair;\n"+shader.vertexShader.replace("#include <begin_vertex>",
      "#include <begin_vertex>\n hair=position;");
    shader.fragmentShader="varying vec3 hair;uniform float marking;\n"+shader.fragmentShader.replace("#include <color_fragment>",`
      #include <color_fragment>
      float u=hair.z,v=hair.y,x=hair.x;
      float grain=sin(410.*v+38.*sin(3.*u+9.*x))*sin(355.*x+46.*sin(8.*v+2.*u));
      float ripple=sin(14.*u+3.*v)+sin(9.*v+4.*x)+.47*sin(24.*x+17.*v-5.*u+marking);
      float wavy=ripple*.068+.026*sin(47.*v+52.*u)+.014*sin(122.*x-69.*u);
      float whiskers=sin(306.*u+15.*x+28.*v+5.*sin(36.*v+40.*u));
      vec3 fur;
      ${horse?`
      float light=.7+.17*sin(3.*marking+3.*u)+.18*ripple+.22*smoothstep(.5,1.,v);
      fur=vec3(.306,.101,.043)*light;
      fur*=.36+.64*smoothstep(.16,.54,v);
      if(u>.82 && v>.95){
        fur=mix(fur,vec3(.068,.034,.023),smoothstep(.878,1.04,u-.07*v+.025*ripple));
        if(v>1.15 && abs(x)<.011+.002*ripple)fur=vec3(.67,.55,.43);
      }
      float crest=smoothstep(.994,1.054,v)*smoothstep(.15,.29,u)*(1.-smoothstep(.675,.73,u));
      float line=v-.80*u-.805-.22*abs(x)+.015*whiskers;
      fur=mix(fur,vec3(.042,.017,.009)*(.9+.18*whiskers),crest*smoothstep(.002,.061,line));
      if(u<-.618 && v<.94)fur=vec3(.029,.013,.008);
      if(v<.193+wavy*.21 && abs(x)>.052 && ((u<0. && x<0.) || (u>0. && x>0.)))fur=vec3(.78,.717,.60);`
      :`
      float pigment=sin(10.*u+2.7*v+marking+2.*x)+.72*cos(18.*x+4.*v)+wavy*4.
        +.43*sin(18.*v+4.*u+14.*x)+.21*sin(19.*u-10.*v);
      float pied=smoothstep(.15,.25,pigment+.04*grain);
      if(u>.71)pied=smoothstep(.013,.027,abs(x)+.042*(.84-v)+wavy*.053);
      fur=mix(vec3(.792,.746,.63),vec3(.024,.018,.015),pied);
      if(v<.47 && u<-.12 && u>-.55 && abs(x)<.10) fur=vec3(.59,.32,.214);
      if(u<-.68 && v<.72)fur=mix(vec3(.072,.044,.025),vec3(.69,.59,.45),smoothstep(.33,.5,v));
      if(u>.91 && v<.585+.014*ripple)fur=vec3(.505,.241,.164);
      `}
      if(v<.064 && abs(x)>.053)fur=vec3(.056,.038,.028);
      if(u>.884 && v>.46 && v<1.24)fur*=.98+.04*whiskers;
      diffuseColor.rgb=fur*(.993+.039*grain+.03*ripple);`);
  };
  return material;
}

function bind(horse:boolean,index:number){
  const template=horse?skins.horse:skins.cow;
  const g=new T.BufferGeometry();
  const p=new Int16Array(bytes(template.position).buffer);
  g.setAttribute("position",new T.BufferAttribute(Float32Array.from(p,x=>x/16000),3));
  g.setAttribute("skinIndex",new T.Uint8BufferAttribute(new Uint8Array(bytes(template.joints).buffer),4));
  g.setAttribute("skinWeight",new T.Uint8BufferAttribute(new Uint8Array(bytes(template.weights).buffer),4,true));
  g.setIndex(new T.BufferAttribute(new Uint16Array(bytes(template.faces).buffer),1));
  g.computeVertexNormals();
  const mesh=new T.SkinnedMesh(g,coat(horse,index));
  mesh.castShadow=mesh.receiveShadow=true;
  mesh.boundingSphere=new T.Sphere(new T.Vector3(0,.75,0),2);
  const bones=template.rest.map(()=>{
    const b=new T.Bone();
    b.matrixAutoUpdate=false;
    mesh.add(b);
    return b;
  });
  mesh.bind(new T.Skeleton(bones));
  g.addEventListener("dispose",()=>mesh.skeleton.dispose());
  const rest=template.rest.map(pair=>pair.map(p=>new T.Vector3().fromArray(p)));
  const old=new T.Vector3(),next=new T.Vector3(),q=new T.Quaternion(),origin=new T.Vector3();
  const extend=new T.Matrix4();
  const pose=(i:number,a:T.Vector3,b:T.Vector3)=>{
    const [p,r]=rest[i],m=bones[i].matrix;
    old.subVectors(r,p);next.subVectors(b,a);
    const length=next.length()/old.length();
    old.normalize();next.normalize();
    q.setFromUnitVectors(old,next);
    const {x,y,z}=old,k=length-1;
    extend.set(1+k*x*x,k*x*y,k*x*z,0,k*y*x,1+k*y*y,k*y*z,0,k*z*x,k*z*y,1+k*z*z,0,0,0,0,1);
    m.makeRotationFromQuaternion(q).multiply(extend);
    origin.copy(p).applyMatrix4(m).negate().add(a);
    m.setPosition(origin);
    bones[i].matrixWorldNeedsUpdate=true;
  };
  return {mesh,bones,rest,pose};
}

export function quadruped(a:Actor,atlas:Atlas,index:number) {
  const horse=a.animal!.species==="horse";
  const group=new T.Group(),{mesh,bones,rest,pose}=bind(horse,index);
  group.add(mesh);
  const [poll,nose]=rest[2];
  // The nostril landmark is above the lower lip. Resolve contact against
  // the deformed muzzle itself, including cross-slope and head tilt.
  const lip:T.Vector3[]=[];
  if(a.animal!.action==="graze"){
    const {position,skinIndex}=mesh.geometry.attributes;
    for(let i=0;i<position.count;i++)if(skinIndex.getX(i)===2 && position.getY(i)<nose.y+.089)
      lip.push(new T.Vector3().fromBufferAttribute(position,i));
  }
  const vertex=new T.Vector3();
  const dark=new T.MeshStandardMaterial({color:0x211a18,roughness:.54});
  const eyes=new T.MeshStandardMaterial({color:0x0f0d0c,roughness:.19});
  for(const side of [-1,1]){
    const eye=new T.Mesh(new T.SphereGeometry(.019,12,8),eyes);
    eye.position.lerpVectors(poll,nose,.24);
    eye.position.x=side*(horse?.084:.102);
    eye.position.z+=.028;
    bones[2].add(eye);
    const nostril=new T.Mesh(new T.SphereGeometry(.014,10,6),dark);
    nostril.position.copy(nose);nostril.position.x=side*(horse?.046:.061);
    nostril.position.z+=.061;
    nostril.scale.set(1,1.38,1);
    bones[2].add(nostril);
  }
  if(horse){
    // A tapered fall along the crest, bound to the neck instead of the head.
    const points:number[]=[],indices:number[]=[];
    for(let i=0;i<=42;i++){
      const t=i/42,span=Math.sin(Math.PI*t)**.6;
      const z=.284+.41*t,y=1.066+t*.343+.022*span;
      const drop=(.13+.035*Math.sin(t*73))*span;
      points.push(-.061*span,y-.068,z,0,y+(.022+.013*Math.sin(t*67))*span,z,.105*span,y-drop,z-.049*span);
      if(i>0)for(const k of [3*i,3*i+1])indices.push(k-3,k,k+1,k+1,k-2,k-3);
    }
    const strand=new T.BufferGeometry();
    strand.setAttribute("position",new T.Float32BufferAttribute(points,3));strand.setIndex(indices);
    strand.computeVertexNormals();
    const mane=new T.Mesh(strand,new T.MeshStandardMaterial({color:0x382016,side:T.DoubleSide}));
    bones[1].add(mane);
  }
  const ground=tile(atlas,0,0).terrain?.height;
  function animate(t:number){
    const {height:h,joint,down,phase,stance}=skeleton(a,t,(index*.293+atlas.seed%37/37)%1);
    group.scale.setScalar(h);
    const sin=Math.sin(group.rotation.y),cos=Math.cos(group.rotation.y);
    const floor=(x:number,z:number)=>ground?
      (sampleGrid(ground,48+group.position.x+h*(z*sin+x*cos),48-group.position.z+h*(x*sin-z*cos))-group.position.y)/h:0;
    const slope=T.MathUtils.clamp(floor(0,.5)-floor(0,-.5),-.27,.27);
    const bob=a.speed?-.012*Math.cos(2*phase):.003*Math.sin(2*t+index);
    const at=(p:T.Vector3)=>{
      const out=p.clone();
      out.y+=slope*p.z+bob;
      return out;
    };
    pose(0,at(rest[0][0]),at(rest[0][1]));
    const anchor=at(rest[1][0]),head=at(poll);
    if(a.speed){
      const [z,y]=joint("poll"),coeff=biology.gait[a.animal!.species].joints.poll;
      head.z+=z-coeff[0][0];head.y+=y-coeff[1][0];
    }
    head.z+=down*((horse?.954:.922)-poll.z);
    head.y+=down*((horse?.409:.426)-head.y)+.011*Math.sin(t*2+index);
    const muzzle=at(nose);
    if(a.speed){
      const [z,y]=joint("nostril"),coeff=biology.gait[a.animal!.species].joints.nostril;
      muzzle.z+=z-coeff[0][0];muzzle.y+=y-coeff[1][0];
    }
    if(!a.speed){
      const sweep=.105*Math.sin(t*.91+index*2.3)+.031*Math.sin(t*2.7+index);
      head.x+=sweep*.51;
      muzzle.x+=sweep;
    }
    muzzle.z+=down*(1.081-nose.z);
    muzzle.y+=down*(floor(0,muzzle.z)+.078-muzzle.y)+.009*Math.sin(t*3+index);
    pose(2,head,muzzle);
    if(lip.length && down>.54){
      let gap=Infinity;
      for(const p of lip){
        vertex.copy(p).applyMatrix4(bones[2].matrix);
        gap=Math.min(gap,vertex.y-floor(vertex.x,vertex.z));
      }
      const adjust=.004+.009*(1+Math.sin(3*t+index))-gap;
      // Keep terrain contact while chewing without pinning a rising head.
      const contact=Math.max(adjust,adjust*T.MathUtils.smoothstep(down,.9,.98));
      head.y+=contact;muzzle.y+=contact;
      pose(2,head,muzzle);
    }
    pose(1,anchor,head);
    const middle=at(rest[3][1]),end=at(rest[4][1]);
    middle.x+=.054*Math.sin(2*t+index);end.x+=.14*Math.sin(2*t-1+index);
    end.z-=.048*Math.cos(phase);
    pose(3,at(rest[3][0]),middle);pose(4,middle,end);
    const center=moving(a,t),behind=moving(a,t-.12),ahead=moving(a,t+.12);
    const yaw0=Math.atan2(ahead.x-behind.x,behind.y-ahead.y),co=Math.cos(yaw0),sn=Math.sin(yaw0);
    let i=5;
    for(const side of [-1,1])for(const fore of [true,false]){
      const root=at(rest[i][0]),x=root.x;
      const target=(name:Joint,k:number)=>{
        const bone=rest[i+k][0],p=at(bone);
        if(a.speed){
          const [z,y]=joint(name,side),coeff=biology.gait[a.animal!.species].joints[name];
          p.z+=z-coeff[0][0];
          p.y+=y-coeff[1][0]+slope*(z-coeff[0][0]);
        }
        return p;
      };
      const elbow=target(fore?"elbow":"stifle",1),knee=target(fore?"knee":"hock",2);
      const ankle=target(fore?"Ffetlock":"Hfetlock",3),foot=target(fore?"Fhoof":"Hhoof",4);
      const lift=joint(fore?"Fhoof":"Hhoof",side)[1];
      const contact=stance(fore,side);
      if(contact.weight){
        const p=moving(a,contact.time);
        const prev=moving(a,contact.time-.12),next=moving(a,contact.time+.12);
        const yaw=Math.atan2(next.x-prev.x,prev.y-next.y),z=rest[i+4][0].z;
        const dx=(p.x-center.x)/h+x*Math.cos(yaw)+z*Math.sin(yaw);
        const dz=(center.y-p.y)/h+z*Math.cos(yaw)-x*Math.sin(yaw);
        const lateral=(dx*co-dz*sn-foot.x)*contact.weight;
        const shift=(dx*sn+dz*co-foot.z)*contact.weight;
        foot.x+=lateral;foot.z+=shift;
        ankle.x+=lateral;ankle.z+=shift;
        knee.x+=lateral*.56;knee.z+=shift*.42;
      }
      const cross=Math.abs(floor(foot.x+.04,foot.z)-floor(foot.x-.04,foot.z));
      foot.y=floor(foot.x,foot.z)+.0355+cross*.49+lift*(1-contact.weight);
      ankle.y=foot.y+.074;
      // The hock and carpus may flex, but neither can invert below the pastern.
      knee.y=Math.max(knee.y,ankle.y+.103);
      pose(i,root,elbow);pose(i+1,elbow,knee);pose(i+2,knee,ankle);pose(i+3,ankle,foot);
      const incline=floor(foot.x,foot.z+.0235)-floor(foot.x,foot.z-.0235);
      pose(i+4,foot,foot.clone().add(new T.Vector3(0,incline,.047)));
      i+=5;
    }
  }
  return {group,animate};
}
