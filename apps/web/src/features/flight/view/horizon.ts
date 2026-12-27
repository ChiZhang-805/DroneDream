import * as T from "three";
import {fit,surfaces} from "../world/neural";
import {across,blend,passage,sector,seedFor,span,tile,type Atlas,type Block} from "../world/atlas";
import type {Config,State,World} from "../control/pilot";
import {point} from "../world/space";
import {canopy,fork,gable,meadow,ridge,solar} from "../world/landscape";

// The same uniforms are shared across resident tiles. Patterns are anchored
// in world metres, including at the join between two independently built tiles.
function materials(a:Atlas) {
  const art=a.design;
  // A metre-per-texel footprint follows the loaded window. The origin moves
  // with the texture, so shoreline clearance and contact shading never scroll.
  const size=span*5;
  const imprint=new T.DataTexture(new Uint8Array(size*size*4),size,size,T.RGBAFormat);
  imprint.minFilter=imprint.magFilter=T.LinearFilter;
  const uniforms={
    imprint:{value:imprint},corner:{value:new T.Vector2()},extent:{value:size},
    sunRay:{value:new T.Vector3()},sunPower:{value:0},
    seconds:{value:0},night:{value:0},snow:{value:0},wet:{value:0},
    foliage:{value:new T.Color()},timber:{value:new T.Color()},transfer:{value:new T.Vector2()},
    street:{value:art.street??0},cover:{value:art.cover},ink:{value:art.ink},river:{value:art.water},accent:{value:new T.Color(art.accent)},
    mist:{value:art.cloudSea?1:0},
    glow:{value:0},tintLand:{value:0},phase:{value:(a.seed%8191)/115},gloss:{value:art.gloss},
  };
  const grain=`
    uniform float seconds, phase, night, snow, wet, ink, river, gloss, glow, cover, mist, street;
    uniform vec3 accent,foliage,timber,sunRay;
    uniform float sunPower;
    uniform vec2 transfer;
    varying vec3 worldSpot;
    float speck(vec2 p) {
      vec3 q=fract(vec3(p.xyx)*vec3(.1031,.1030,.0973));
      q+=dot(q,q.yzx+33.33);
      return fract((q.x+q.y)*q.z);
    }
    float brush(vec2 p){
      vec2 u=fract(p);u=u*u*(3.-2.*u);
      vec2 v=floor(p);
      return mix(mix(speck(v),speck(v+vec2(1.,0.)),u.x),
        mix(speck(v+vec2(0.,1.)),speck(v+vec2(1.)),u.x),u.y);
    }
  `;
  const floor=new T.MeshStandardMaterial({color:art.ground});
  floor.customProgramCacheKey=()=>"land";
  floor.onBeforeCompile=s=>{
    Object.assign(s.uniforms,uniforms);
    s.vertexShader="varying vec3 worldSpot;\n"+s.vertexShader.replace("#include <begin_vertex>",`
      #include <begin_vertex>
      worldSpot=(modelMatrix*vec4(position,1.)).xyz;
    `);
    s.fragmentShader="uniform sampler2D imprint; uniform vec2 corner; uniform float extent,tintLand;\n"+grain+s.fragmentShader.replace("#include <color_fragment>",`
      #include <color_fragment>
      vec2 land=worldSpot.xz;
      float fogField=brush(land*.021+phase);
      float closeup=1.-smoothstep(14.,79.,length(vViewPosition));
      float grain=.46*brush(land*.21)+.35*fogField+.19*brush(land*4.3);
      vec2 st=(vec2(land.x,-land.y)-corner)/extent;
      vec2 px=vec2(1.3/extent,0.);
      vec4 footprint=texture2D(imprint,st);
      float center=footprint.r;
      float around=.25*(texture2D(imprint,st+px.xy).r+texture2D(imprint,st-px.xy).r+
        texture2D(imprint,st+px.yx).r+texture2D(imprint,st-px.yx).r);
      float contact=clamp(.53*center+.62*around,0.,1.);
      vec2 blur=vec2(.74/extent,.38/extent);
      float projected=texture2D(imprint,st+blur).b+texture2D(imprint,st-blur).b+
        texture2D(imprint,st+vec2(-blur.y,blur.x)).b+texture2D(imprint,st+vec2(blur.y,-blur.x)).b;
      float groundShade=projected*.25*sunPower*smoothstep(28.,64.,length(vViewPosition));
      float stream=abs(sin(land.x*.014+sin(land.y*.025+phase)*.38+.13*sin(land.y*.06)));
      // Keep both pedestrian tracks and the takeoff point on a continuous bank.
      float path=length(land-vec2(0.,clamp(land.y,-23.,0.)));
      float launch=1.-smoothstep(2.35,5.25,path);
      float shore=.041*(fogField-.5)+.034*(brush(land*.33)-.5);
      shore+=.018*(brush(land*.82+phase)-.5);
      float inlet=brush(land*.139+phase)*.64+.36*brush(land*.49);
      float banksAndStreams=footprint.g*255.-128.;
      float bank=max(0.,banksAndStreams/127.)+(inlet-.5)*.55;
      // Blend access banks into the channel with a smooth union so the
      // waterline never forms a hard corner at a projected footprint.
      float valley=stream-river*.93;
      float bankEdge=.28*(max(launch,bank)-.32);
      float fillet=max(.042-abs(valley-bankEdge),0.);
      float edge=max(valley,bankEdge)+fillet*fillet/.168+shore;
      float crossing=clamp(-banksAndStreams/128.,0.,1.);
      edge=mix(edge,min(edge,max(.24*(launch-.32),.106-.22*crossing+.68*shore)),smoothstep(.0,.32,crossing));
      float feather=max(.006,fwidth(edge));
      float water=step(.005,river)*(1.-smoothstep(-feather,feather,edge));
      float banks=step(.005,river)*(1.-smoothstep(.0,.056,abs(edge)));
      vec2 current=land*vec2(.48,1.55)+vec2(seconds*.24,-seconds*.71);
      float ripple=brush(current+2.3*grain)*.68+.32*brush(current*2.27-vec2(seconds*.45,0.));
      // Vegetation follows continuous world coordinates, including across
      // tile edges. Preserve exposed soil, built areas and dry or frozen biomes.
      float lane=smoothstep(.18,.84,footprint.a+.35*(grain-.5)+.19*(inlet-.5));
      float walk=max(lane,(1.-smoothstep(1.98,2.25+.32*grain,path))*step(.005,river));
      float growth=smoothstep(.04,.36,cover)*(1.-snow);
      float sward=brush(land*.053+phase)*.57+brush(land*.48)*.26+.17*grain;
      float grass=growth*smoothstep(.0,.40,sward+.08*banks);
      vec3 meadow=mix(vec3(.045,.19,.085),vec3(.42,.62,.13),smoothstep(.16,.82,sward));
      meadow=mix(meadow,foliage*(.54+sward),transfer.x*.38);
      diffuseColor.rgb=mix(diffuseColor.rgb,meadow,grass*(1.-tintLand));
      diffuseColor.rgb*=.67+grain*.73+.13*closeup*(speck(floor(land*25.))-.5);
      diffuseColor.rgb=mix(diffuseColor.rgb,vec3(.63,.51,.32),banks*.8);
      diffuseColor.rgb=mix(diffuseColor.rgb,vec3(.86,.91,.96),snow*(.64+.32*grain));
      vec2 cobble=land*vec2(1.46,2.42);
      cobble.x+=mod(floor(cobble.y),2.)*.5;
      // Filter the mortar in metres. The offset on alternate rows must
      // not be interpreted as a change in pixel size at every joint.
      vec2 edgeDist=(.5-abs(fract(cobble)-.5))/vec2(1.46,2.42);
      float pixel=max(.001,max(fwidth(land.x),fwidth(land.y)));
      float joint=min(edgeDist.x,edgeDist.y)+.005*(inlet-.5);
      float joints=mix(smoothstep(.003-pixel,.013+pixel,joint),.94,smoothstep(.025,.19,pixel));
      float grit=brush(land*14.)-.5;
      float limestone=brush(land*2.34+grain*.9)-.5;
      float fleck=grit*(1.-smoothstep(.014,.078,pixel));
      float pore=1.-smoothstep(.005,.06,abs(grit+.11*limestone));
      vec3 trail=vec3(.56,.45,.30)*(.67+.23*grain+.16*speck(floor(cobble))
        +.15*limestone+.15*fleck-.077*pore*closeup);
      vec3 dirt=mix(vec3(.24,.135,.071),vec3(.72,.568,.304),grain+.14*(speck(floor(land*7.))-.5));
      trail=mix(trail*(.78+.22*joints),dirt,lane*smoothstep(.15,.4,cover)*.87);
      diffuseColor.rgb=mix(diffuseColor.rgb,trail,walk*(1.-snow));
      // Pave the streets the path solver already traced between doors,
      // leaving the banks, plant footprints and building pads untouched.
      float paved=smoothstep(.51-.32*street,.66-.32*street,footprint.a);
      vec3 stone=vec3(.22,.24,.26)*(.89+.22*grain+.065*fleck);
      stone+=vec3(.26,.19,.09)*(1.-smoothstep(.018,.063,abs(footprint.a-.42)));
      diffuseColor.rgb=mix(diffuseColor.rgb,stone,paved*min(1.,street*4.)*(1.-snow));
      vec3 pool=mix(vec3(.006,.104,.185),vec3(.025,.37,.34),smoothstep(-.15,.01,edge));
      diffuseColor.rgb=mix(diffuseColor.rgb,pool*(.83+.38*ripple)+.03*accent,water);
      float reflection=pow(1.-clamp(abs(dot(normalize(vViewPosition),normalize(vNormal))),0.,1.),4.);
      diffuseColor.rgb=mix(diffuseColor.rgb,vec3(.31,.74,1.),water*reflection*(.57+.11*ripple));
      float foam=1.-smoothstep(.001,.012+feather,abs(edge+.012+.018*(ripple-.5)));
      diffuseColor.rgb=mix(diffuseColor.rgb,vec3(.78,.96,.91),water*foam*.55);
      diffuseColor.rgb*=1.-.24*wet;
      diffuseColor.rgb*=1.-.49*contact;
      diffuseColor.rgb*=mix(vec3(1.),vec3(.39,.54,.75),groundShade);
      diffuseColor.rgb*=.82+.3*brush(land*.034+vec2(seconds*.017,0.));
      diffuseColor.rgb+=vec3(.94,1.,1.)*.58*water*smoothstep(.78,.95,ripple)*closeup;
    `).replace("#include <roughnessmap_fragment>",`
      #include <roughnessmap_fragment>
      roughnessFactor=mix(.92-.35*gloss,.19,max(water,.76*wet));
    `).replace("#include <normal_fragment_maps>",`
      #include <normal_fragment_maps>
      // Analytic slopes in world space keep the highlights in place when
      // the camera turns or the terrain window advances to its next cell.
      vec2 drift=land+vec2(grain-.5,inlet-.5)*1.7;
      float chop=brush(land*1.9+vec2(-seconds*.19,seconds*.36));
      vec2 waves=vec2(.033,.068)*cos(dot(drift,vec2(1.6,3.3))-seconds*1.37+phase)
        +vec2(.051,-.021)*cos(dot(drift,vec2(5.4,-2.2))+seconds*2.1+3.*ripple)
        +vec2(.017,.036)*cos(dot(land,vec2(7.7,15.6))-seconds*2.86+6.*chop)*closeup;
      float distantWave=smoothstep(.15,.86,length(fwidth(land)));
      waves=mix(waves,vec2(.018,-.012)*sin(dot(drift,vec2(.6,1.3))+seconds*.84),distantWave);
      waves+=vec2(chop-.5,ripple-.5)*(.17-.11*distantWave);
      waves*=.83+wet*.64+.24*ripple;
      vec3 waterN=normalize(vec3(waves.x,1.,waves.y));
      normal=normalize(mix(normal,mat3(viewMatrix)*waterN,water));
    `).replace("#include <emissivemap_fragment>",`
      #include <emissivemap_fragment>
      vec3 eye=normalize(cameraPosition-worldSpot);
      vec3 rippleN=normalize(waterN+vec3((grain-.5)*.09,0.,(ripple-.5)*.14));
      float glitter=clamp(dot(reflect(-eye,rippleN),sunRay),0.,1.);
      vec3 sunTint=mix(vec3(1.,.53,.21),vec3(1.,.95,.75),smoothstep(.04,.57,sunRay.y));
      totalEmissiveRadiance+=sunTint*water*sunPower*(1.-groundShade)*(.45*pow(glitter,37.)+2.3*pow(glitter,380.));
      totalEmissiveRadiance+=glow*water*vec3(.04,.71,.95)*(.36+.16*ripple+.32*banks);
      if(mist>.5){
        // Look through the floor at layers below the launch surface. The
        // projected depths introduce parallax without moving colliders.
        vec2 slope=eye.xz/max(.09,eye.y);
        float mass=0.;
        for(int k=0;k<4;k++){
          float depth=float(k);
          vec2 at=(land-slope*(2.+depth*3.)+seconds*vec2(.42,.18)+phase)*.039;
          float billow=brush(at)*.62+brush(at*2.75)*.26+.12*brush(at*8.);
          mass+=(1.-mass)*smoothstep(.28,.74,billow+.045*depth)*.65;
        }
        vec3 vapor=mix(vec3(.115,.065,.32),vec3(.89,.73,.99),mass*mass);
        vapor+=vec3(.36,.18,.065)*smoothstep(.67,.88,mass);
        float veil=(1.-water)*smoothstep(2.1,4.6,length(land));
        diffuseColor.rgb=mix(diffuseColor.rgb,vapor*.49,veil);
        totalEmissiveRadiance+=veil*vapor*(.33+.24*night);
      }
    `);
  };
  const solid=new T.MeshStandardMaterial({roughness:.74});
  solid.customProgramCacheKey=()=>"structure";
  solid.onBeforeCompile=s=>{
    Object.assign(s.uniforms,uniforms);
    const facade="varying vec4 panes; varying vec3 recess; varying float sprig;\n";
    s.vertexShader=facade+"uniform float seconds; varying vec3 worldSpot; varying float finish; varying vec2 panel; attribute float surfaceKind;\n"+s.vertexShader.replace(
      "#include <begin_vertex>",`
        #include <begin_vertex>
        finish=surfaceKind;
        vec3 axis=abs(normal);
        vec3 metres=position*vec3(length(instanceMatrix[0].xyz),length(instanceMatrix[1].xyz),length(instanceMatrix[2].xyz));
        panel=axis.y>.9 ? metres.xz : vec2(axis.x>axis.z?metres.z:metres.x,metres.y);
        worldSpot=(modelMatrix*instanceMatrix*vec4(position,1.)).xyz;
        vec3 origin=instanceMatrix[3].xyz;
        float seed=dot(origin.xz,vec2(.371,.619));
        panes=vec4(0.);
        if(finish< -1.5) {
          // Continuous cylindrical coordinates with a periodic seam.
          float a=atan(position.z,position.x);
          panes=vec4(a*1.909859,metres.y/2.15,seed,0.);
        }
        recess=vec3(0.);
        sprig=0.;
        if(abs(finish-1.)<.25 && axis.y<.1){
          bool side=axis.x>axis.z;
          vec3 east=side?instanceMatrix[2].xyz:instanceMatrix[0].xyz;
          vec3 up=instanceMatrix[1].xyz;
          vec3 depth=side?instanceMatrix[0].xyz:instanceMatrix[2].xyz;
          vec3 ray=worldSpot-cameraPosition;
          // Grid lines belong to the window. Flying past it, turning a corner
          // and bobbing on a floating island must not change which room is lit.
          vec2 count=max(vec2(1.),floor(vec2(length(east)/1.72,length(up)/2.7)+.5));
          panes=vec4((vec2(side?position.z:position.x,position.y)+.5)*count,
            seed+dot(origin.xz,vec2(.053,.137))+length(up)*.23,1.);
          recess=vec3(dot(ray,normalize(east)),dot(ray,normalize(up)),abs(dot(ray,normalize(depth))));
        }
        if(abs(finish-5.)<.25){
          float reach=clamp(length(position.xz)*2.,0.,1.);
          float crown=position.y+.5;
          float gust=sin(seconds*1.48+seed*.4+dot(position.xz,vec2(4.,2.)));
          float branch=sin(seed+position.y*13.+position.z*4.);
          // The outline stays inside the crown used by the flight planner.
          // Crown asymmetry follows the rooted tree through every tile and
          // LOD change. Bend the upper growth toward a gap in the stand.
          vec2 lightGap=vec2(cos(seed*1.79),sin(seed*1.79));
          float tier=sin(8.*position.y+seed*1.34);
          float sunward=dot(position.xz,lightGap);
          transformed.xz*=.88+.055*branch+.055*tier+.125*sunward;
          transformed.xz+=lightGap*.055*crown*crown;
          transformed.y+=.21*sunward*crown*(1.-crown);
          transformed.xz+=vec2(.018,.009)*gust*crown;
          transformed.xz*=min(1.,.487/max(.001,length(transformed.xz)));
          sprig=clamp(.19+.47*reach+.31*crown+.12*branch,0.,1.);
          worldSpot=(modelMatrix*instanceMatrix*vec4(transformed,1.)).xyz;
        }
      `);
    s.fragmentShader=grain+facade+"varying float finish; varying vec2 panel;\n"+s.fragmentShader.replace("#include <color_fragment>",`
      #include <color_fragment>
      vec2 uvM=panel;
      float nearWeight=1.-smoothstep(13.,70.,length(vViewPosition));
      float shine=step(.5,finish)*(1.-step(4.5,finish));
      float patina=brush(uvM*1.2)*.7+.3*brush(uvM*7.);
      if(finish>9.5){
        // A common world-space field keeps neighbouring sheets continuous.
        float height=worldSpot.y+seconds*(finish>10.5?-4.2:4.2);
        vec2 film=worldSpot.xz*5.3;
        float streak=brush(film+vec2(height*.36,height*.18));
        float spray=brush(film*.41+vec2(0.,height*1.52));
        float resolved=1.-smoothstep(.25,1.1,length(fwidth(film)));
        diffuseColor.rgb=mix(diffuseColor.rgb*.81,vec3(.89,.99,1.),
          smoothstep(.41,.93,.64*streak+.36*spray)*resolved+.23*(1.-resolved));
      } else if(finish>8.5){
        vec2 roof=vec2(uvM.x*3.6,uvM.y*4.8);
        vec2 footprint=fwidth(roof);
        float row=floor(roof.y);
        roof.x+=mod(row,2.)*.5;
        float groove=.5+.5*cos(6.283185*roof.x);
        float shade=smoothstep(.02,.38,fract(roof.y));
        float detail=1.-smoothstep(.12,.68,length(footprint));
        float glaze=.72+.32*shade+.24*groove+.16*speck(floor(roof));
        diffuseColor.rgb*=mix(1.,glaze,detail*nearWeight);
      } else if(finish>7.5){
        float up=clamp(inverseTransformDirection(normalize(vNormal),viewMatrix).y,0.,1.);
        vec2 face=vec2(worldSpot.x+worldSpot.z*.77,worldSpot.y);
        float fissure=brush(face*vec2(.88,.17)+phase);
        float fold=brush(worldSpot.xz*.092+phase);
        float ledge=worldSpot.y*.68+fold*2.35+brush(worldSpot.xz*.23)*1.2+fissure*.5;
        vec2 drain=worldSpot.xz*.43+vec2(.39*fissure,-.15*worldSpot.y);
        float hollow=abs(brush(drain)-.46);
        float chute=(1.-smoothstep(.012,.115,hollow))*smoothstep(.14,.71,1.-up);
        // Strata end at fractures. Fade unresolved strata rather than
        // widening them into dark stripes across a whole distant slope.
        float span=fwidth(ledge);
        float bed=(1.-smoothstep(.012,.11+.42*span,abs(fract(ledge)-.5)))
          *(1.-smoothstep(.12,.5,span))*smoothstep(.21,.76,fold);
        float grove=brush(worldSpot.xz*.28+worldSpot.y*.16);
        float detail=.5*brush(face*3.7)+.3*brush(worldSpot.yz*6.86-worldSpot.x*.4)+.2*brush(face*12.1);
        float broken=brush(worldSpot.xz*1.25+.45*worldSpot.y+.46*detail);
        float canopy=smoothstep(.04,.54,cover);
        vec3 stone=mix(vec3(.073,.091,.105),vec3(.46,.377,.27),.7*fissure+.3*detail);
        float talus=(1.-smoothstep(.12,2.4,worldSpot.y))*(.3+.7*broken);
        stone=mix(stone,vec3(.41,.285,.173)*(.53+detail),talus);
        stone*=.89+.17*grove+.14*broken-.17*bed*nearWeight-.32*chute;
        vec3 moss=mix(vec3(.019,.11,.056),vec3(.245,.47,.084),grove);
        float lush=canopy*smoothstep(.47,.91,up+.32*broken+.21*grove-.32*detail-.2*talus-.16*chute);
        diffuseColor.rgb=mix(stone,moss*(.61+detail*.6+.24*broken),lush);
      } else if(finish>6.5){
        vec2 grainUV=uvM*vec2(12.,1.5);
        float striae=brush(grainUV+patina*.6);
        float bands=sin(uvM.x*78.+9.*striae+3.*patina);
        float detail=1.-smoothstep(.014,.11,fwidth(uvM.x));
        diffuseColor.rgb=mix(diffuseColor.rgb,timber,transfer.y*.64);
        diffuseColor.rgb*=.82+.31*striae+.13*bands*nearWeight*detail;
      } else if(abs(finish-5.)<.3) {
        float lightness=brush(worldSpot.xz*.48+worldSpot.y*.25);
        float stand=brush(worldSpot.xz*.083+phase);
        vec3 shade=mix(vec3(.009,.075,.053),vec3(.087,.159,.027),stand);
        vec3 tips=mix(vec3(.119,.36,.133),vec3(.54,.73,.076),stand);
        vec3 leaf=mix(shade,tips,lightness);
        float flowers=smoothstep(.18,.69,.49*stand+.51*sprig+.22*lightness);
        leaf=mix(leaf,foliage*(.31+.62*lightness+.44*sprig),transfer.x*flowers);
        float cluster=brush(worldSpot.xy*2.1+worldSpot.z*.35);
        float stipple=brush(worldSpot.xz*8.3+worldSpot.y*5.1);
        float green=max(smoothstep(.03,.30,cover)*.81,transfer.x*.96);
        diffuseColor.rgb=mix(diffuseColor.rgb,leaf,green);
        float detail=1.-smoothstep(.024,.19,length(fwidth(worldSpot)));
        float flecks=brush(worldSpot.xy*14.4+worldSpot.z*8.7);
        diffuseColor.rgb*=(.43+.66*cluster+.33*stipple+.32*detail*(flecks-.5))*(.5+.74*sprig);
      } else if(finish>5.5) {
        vec2 tile=uvM*vec2(2.1,4.4);
        vec2 footprint=fwidth(tile);
        tile.x+=.5*mod(floor(tile.y),2.);
        vec2 seam=abs(fract(tile+.5)-.5);
        float mortar=1.-smoothstep(.012,.05+min(.3,length(footprint)),min(seam.x,seam.y));
        mortar=mix(mortar,.17,smoothstep(.16,.7,length(footprint)));
        float fired=speck(floor(tile)+floor(worldSpot.y*.08)+phase);
        // Attenuate small bricks before they turn into flashing pixels in
        // a travelling camera. Rain darkens the foot of the masonry.
        float legible=nearWeight*(1.-smoothstep(.26,.78,length(footprint)));
        float stain=(1.-smoothstep(.02,.65+.43*patina,worldSpot.y))*(.12+.25*wet);
        diffuseColor.rgb*=1.-stain;
        diffuseColor.rgb*=mix(vec3(1.),vec3(.84+.26*fired,.79+.33*fired,.7+.51*fired),legible);
        diffuseColor.rgb=mix(diffuseColor.rgb,vec3(.72,.60,.51),.48*mortar*nearWeight);
      } else if(abs(finish-1.)<.3 && panes.w>.5) {
        vec2 cell=fract(panes.xy);
        vec2 seam=min(cell,1.-cell);
        float pixel=min(.14,max(.002,length(fwidth(panes.xy))));
        float frame=1.-smoothstep(.019-pixel,.028+pixel,min(seam.x,seam.y));
        float bar=1.-smoothstep(.008-pixel,.012+pixel,abs(cell.y-.72));
        frame=max(frame,bar);
        float room=speck(floor(panes.xy)+panes.z+phase);
        vec2 ray=clamp(recess.xy/max(.01,recess.z),vec2(-5.),vec2(5.));
        vec2 back=cell+ray*.31;
        vec2 reveal=min(back,1.-back);
        float wall=smoothstep(-pixel,.03+pixel,min(reveal.x,reveal.y));
        float lit=step(.57,room)*night;
        float shade=.54+.41*wall+.12*clamp(back.y,0.,1.);
        vec2 cloth=cell+.055*ray;
        float fold=sin((cloth.x+room)*62.);
        float drape=1.-smoothstep(.09,.18+pixel,min(cloth.x,1.-cloth.x)+.073*cloth.y+.02*fold);
        float curtain=drape*step(.29,room)*nearWeight;
        vec3 fabric=mix(vec3(.67,.42,.23),vec3(.53,.66,.58),step(.73,room));
        // Interior parallax is anchored behind the window plane. Keep
        // silhouettes stable on revisit and filter them at grazing angles.
        float roomDetail=nearWeight*(1.-smoothstep(.025,.105,pixel))*wall;
        float shelf=1.-smoothstep(.012,.024+pixel,abs(back.y-(.19+.24*room)));
        float pot=1.-smoothstep(.042,.058+pixel,length((back-vec2(.28+.41*room,.28+.24*room))*vec2(.75,1.)));
        float objects=max(pot,shelf)*roomDetail*step(.42,room);
        shade*=1.-.56*objects;
        vec3 inside=mix(diffuseColor.rgb,vec3(.86,.54,.29),.38*lit*wall);
        vec3 roomColor=mix(inside,fabric*(.44+.11*fold),curtain)*shade;
        diffuseColor.rgb=mix(roomColor,vec3(.041,.052,.06),frame*nearWeight);
        totalEmissiveRadiance+=lit*(1.-frame)*shade*(1.-.67*curtain)*vec3(.78,.36,.084);
      } else if(finish< -1.5) {
        vec2 cut=vec2(panes.x+panes.y,panes.x-panes.y);
        vec2 seam=abs(fract(cut)-.5);
        float cell=step(.5,speck(floor(cut)+panes.z));
        // Integrate the width of each lead strip over the pixel footprint.
        // A thresholded centre sample turned thin diagonal bars into dots.
        vec2 width=max(fwidth(cut),vec2(.006));
        vec2 distToStrip=.5-seam;
        vec2 lo=distToStrip-width*.5,hi=distToStrip+width*.5;
        vec2 coverage=(clamp(hi,-.043,.043)-clamp(lo,-.043,.043))/width;
        float detail=1.-smoothstep(.24,.78,max(width.x,width.y));
        float lead=mix(.165,coverage.x+coverage.y-coverage.x*coverage.y,detail);
        vec3 jewel=mix(diffuseColor.rgb,diffuseColor.brg,.34*cell*detail);
        diffuseColor.rgb=mix(jewel,vec3(.95,.58,.19),lead);
        totalEmissiveRadiance+=diffuseColor.rgb*(.36+.39*night+.36*lead);
      } else if(finish<-.5) {
        // Glass objects have continuous reflections, not facade mullions.
        diffuseColor.rgb*=.76+.24*patina;
      } else if(finish<.5) {
        float wash=brush(worldSpot.xz*1.64+worldSpot.y*.21);
        float plaster=brush(panel*24.);
        float dirt=1.-smoothstep(.04,.54+.94*wash,worldSpot.y);
        diffuseColor.rgb*=.94+.13*wash-.29*dirt+.15*(plaster-.5)*nearWeight;
      } else if(abs(finish-4.)<.3) {
        diffuseColor.rgb+=.1*sin(seconds*1.9+worldSpot.z*6.+patina*3.);
      }
      diffuseColor.rgb*=1.-wet*.19+.12*(patina-.5);
    `).replace("#include <roughnessmap_fragment>",`
      #include <roughnessmap_fragment>
      roughnessFactor=mix(.94-.48*gloss,.18,shine);
      if(finish<-.5) roughnessFactor=.115;
      roughnessFactor*=1.-.44*wet;
    `).replace("#include <metalnessmap_fragment>",`
      #include <metalnessmap_fragment>
      metalnessFactor=abs(finish-3.)<.3?.48:.02;
    `).replace("#include <emissivemap_fragment>",`
      #include <emissivemap_fragment>
      float up=clamp(inverseTransformDirection(normal,viewMatrix).y,0.,1.);
      diffuseColor.rgb=mix(diffuseColor.rgb,vec3(.84,.89,.98),snow*pow(up,2.)*.89);
      if(abs(finish-5.)<.3){
        float transmission=pow(max(0.,dot(normalize(worldSpot-cameraPosition),sunRay)),3.);
        totalEmissiveRadiance+=diffuseColor.rgb*sunPower*(.11+.58*transmission)*vec3(1.,1.,.47);
      }
      if(finish>9.5) totalEmissiveRadiance+=diffuseColor.rgb*(.38+.19*night);
      if(abs(finish-2.)<.3) totalEmissiveRadiance+=diffuseColor.rgb*(.13+night*1.65);
      if(abs(abs(finish)-1.)<.3) {
        vec3 reflected=inverseTransformDirection(reflect(-normalize(vViewPosition),normal),viewMatrix);
        float skyBand=smoothstep(.0,.28,reflected.y);
        vec3 reflection=mix(vec3(.029,.067,.046),vec3(.28,.48,.74),skyBand);
        float glint=pow(max(0.,dot(reflected,sunRay)),96.);
        totalEmissiveRadiance+=(1.-night)*(.27*reflection+sunPower*glint*vec3(1.,.69,.34));
        float fresnel=pow(1.-abs(dot(normal,normalize(vViewPosition))),3.);
        totalEmissiveRadiance+=mix(vec3(.12,.19,.3),accent,night)*(.14+.57*fresnel);
        if(finish<-.5) totalEmissiveRadiance+=fresnel*vec3(.34,.76,.94)+
          diffuseColor.rgb*(.11+.32*pow(1.-skyBand,2.));
      }
    `).replace("#include <opaque_fragment>",`
      float luminance=dot(outgoingLight,vec3(.2126,.7152,.0722));
      float steps=floor(7.*luminance+.5)/7.;
      float contour=smoothstep(.0,.28,abs(dot(normal,normalize(vViewPosition))));
      outgoingLight=mix(outgoingLight,outgoingLight*(.22+.78*contour)*(.13+steps)/(.13+luminance),ink);
      #include <opaque_fragment>
    `);
  };
  return {floor,solid,uniforms};
}

function crown(b:Block){
  return b.finish==="leaf" && (b.form==="cone" || b.form==="orb") &&
    (b.group<0 || (b.h>.58*b.w && b.d>.58*b.w));
}
const rockType=(b:Block)=>seedFor(3541,Math.round(b.x*10),Math.round(b.y*10))%65536;
function geometry(b:Block,distant=false,compact=false,spatial:boolean|"basins"=false) {
  const form=b.form;
  if(b.fork) return fork(distant);
  if(crown(b)) return canopy(form==="cone",distant || b.sapling===true,compact || (distant && !!b.sapling));
  if((b.group<0 || b.crag) && form==="gem") return ridge(distant,rockType(b),compact,!!b.crag,spatial);
  switch(form) {
    case "hoop":return new T.TorusGeometry(.5,.054,distant?7:16,distant?32:96);
    case "cone":return new T.ConeGeometry(.5,1,distant?7:12);
    case "drum":return new T.CylinderGeometry(.5,.5,1,distant?8:18);
    case "orb":return new T.SphereGeometry(.5,distant?12:24,distant?8:16);
    case "gem":return new T.IcosahedronGeometry(.5,distant?0:1);
    case "roof":return gable();
    default:return new T.BoxGeometry();
  }
}
type Batch={mesh:T.InstancedMesh;blocks:Block[];animated:boolean;paint:string;shared?:boolean;centres?:number[]};
const finishes=["matte","glass","light","metal","water","leaf","brick","wood"];
function batches(a:Atlas,i:number,j:number,material:T.Material,distant:boolean,compact:boolean,
                 resolve:ReturnType<typeof surfaces>["resolve"]) {
  const shapes=new Map<string,Block[]>();
  const pieces=tile(a,i,j).blocks;
  for(const [index,part] of pieces.entries()) {
    // A collision hoop uses 24 consecutive swept boxes. Reconstruct its
    // centre and axes after placement so the visible rim has no bead seams.
    if(part.arc!==undefined && part.arc!==0) continue;
    let b=part;
    if(part.arc===0){
      const far=pieces[index+12],top=pieces[index+6],bottom=pieces[index+18];
      const h=Math.abs(top.z-bottom.z);
      b={...part,form:"hoop",x:(part.x+far.x)/2,y:(part.y+far.y)/2,
        z:part.z+(part.h-h)/2,w:Math.hypot(part.x-far.x,part.y-far.y),h,d:part.d/.108};
    }
    const key=b.asset?resolve(b,i,j)??b.asset:b.sapling?"young"+b.form:b.fork?"fork":crown(b)?"crown"+b.form:
      b.crag?"crag"+rockType(b):b.group<0 && b.form==="gem"?"terrain"+rockType(b):b.form;
    const rows=shapes.get(key)??[];
    rows.push(b);shapes.set(key,rows);
  }
  const result:Batch[]=[];
  const transform=new T.Object3D(),color=new T.Color();
  for(const blocks of shapes.values()){
    const terrain=blocks[0].group<0 && blocks[0].form==="gem";
    const geometryForTile=geometry(blocks[0],distant,compact,a.design.basins?"basins":a.design.spatial);
    const mesh=new T.InstancedMesh(geometryForTile,material,blocks.length);
    const codes=new Float32Array(blocks.length);
    let animated=false;
    for(const [k,b] of blocks.entries()){
      transform.position.set(b.x,b.z+b.h*.5,-b.y);
      const yaw=b.yaw+(crown(b) && b.w===b.d?b.phase+b.x*.83+b.y*1.62:0);
      transform.rotation.set(b.inverted?Math.PI:0,yaw,0,"YXZ");
      transform.scale.set(b.w,b.h,b.d);
      transform.updateMatrix();
      mesh.setMatrixAt(k,transform.matrix);
      mesh.setColorAt(k,color.set(b.color));
      codes[k]=b.flow?(b.flow===1?10:11):b.form==="roof"?9:terrain?8:b.leaded?-2:b.finish==="glass" && b.form!=="box"?-1:finishes.indexOf(b.finish);
      animated ||= b.wave!==0 || !!b.hand;
    }
    geometryForTile.setAttribute("surfaceKind",new T.InstancedBufferAttribute(codes,1));
    mesh.castShadow=mesh.receiveShadow=!distant;
    mesh.computeBoundingSphere();
    mesh.boundingSphere!.radius+=5;
    result.push({mesh,blocks,animated,paint:"{}"});
  }
  return result;
}

// The sky layer lives above the flight ceiling. Each backbone has a
// travelling tail wave and paired fins. Its orbit is fixed in world space.
function whales(flock=false){
  const mesh=new T.InstancedMesh(new T.SphereGeometry(.5,16,10),
    new T.MeshStandardMaterial({roughness:.61,fog:false,emissive:0x0e1722}),3*24);
  mesh.frustumCulled=false;
  const transform=new T.Object3D(),shade=new T.Color();
  function animate(s:State,c:Config){
    mesh.visible=c.art?.flock??flock;
    if(!mesh.visible) return;
    const [x,y,yaw,epoch]=c.art?.origin??[0,0,0,0];
    const time=s.t-epoch;
    let n=0;
    function piece(east:number,north:number,z:number,w:number,h:number,d:number,heading:number,pitch:number,color:number){
      transform.position.set(east,z,-north);
      transform.rotation.set(0,heading,pitch,"YZX");
      transform.scale.set(w,h,d);
      transform.updateMatrix();
      mesh.setMatrixAt(n,transform.matrix);
      mesh.setColorAt(n++,shade.setHex(color));
    }
    for(let i=0;i<3;i++){
      const angle=yaw+.32*Math.sin(time*.032+i*.39-.39);
      const walk=time*.087+i*2.1;
      const heading=angle+.28*Math.cos(walk);
      const radius=248+48*i+34*Math.sin(walk);
      const cx=x+Math.sin(angle)*radius,cy=y+Math.cos(angle)*radius;
      const height=132+i*15+Math.sin(walk)*6;
      const scale=1-i*.15;
      const place=(u:number,v:number,b:number,w:number,h:number,d:number,pitch:number,spin:number,color:number)=>{
        const t=time*1.32+u*.09+i;
        const bend=Math.max(.22,-u*.19)*Math.sin(t);
        piece(cx+(Math.cos(heading)*u-Math.sin(heading)*v)*scale,
          cy+(Math.sin(heading)*u+Math.cos(heading)*v)*scale,
          height+(bend+b)*scale,w*scale,h*scale,d*scale,heading+spin,pitch,color);
      };
      for(let k=0;k<14;k++){
        const u=16-k*2.9,size=k<5?13-Math.abs(3-k)*.8:12-(k-4)*1.08;
        place(u,0,0,9,size,size*.87,.02*Math.cos(time*1.32+u*.09),0,0x59819d);
      }
      place(7,0,-4.9,23,3.8,8,0,0,0xd5ebe8);
      for(const sign of [-1,1]){
        place(13,sign*5,.2,1.2,1.2,1.2,0,0,0x121d29);
        place(1,sign*7,-2,13,1.9,4,-.12*Math.cos(time+i),-.68*sign,0x49748b);
        place(-23,sign*4,.1,6,1.4,12,.32*Math.sin(time*1.32-2+i),-.49*sign,0x608eac);
      }
    }
    mesh.count=n;
    mesh.instanceMatrix.needsUpdate=true;
    if(mesh.instanceColor) mesh.instanceColor.needsUpdate=true;
  }
  return {mesh,animate};
}

// Paint worn paths between actual front doors. Reject links through
// obstacles and across open water. The alpha channel is only ground cover.
function paths(data:T.DataTexture["image"]["data"],width:number,corner:T.Vector2,doors:Block[],river:number,phase:number){
  const gates=doors.map(b=>{
    const x=b.x-corner.x-.5,y=b.y-corner.y-.5;
    return {x,y,u:x+Math.sin(b.yaw)*3.6,v:y-Math.cos(b.yaw)*3.6,r:b.door==="city"?2.25:1.29};
  });
  const dab=(x:number,y:number,r:number)=>{
    const extent=r+1;
    for(let j=Math.max(0,Math.ceil(y-extent));j<=Math.min(width-1,y+extent);j++)
      for(let i=Math.max(0,Math.ceil(x-extent));i<=Math.min(width-1,x+extent);i++){
        const k=(j*width+i)*4+3;
        const w=Math.min(1,extent-Math.sqrt((x-i)**2+(y-j)**2));
        if(w>0) data[k]=Math.max(data[k],Math.round(255*w));
      }
  };
  for(const a of gates){
    for(let j=0;j<=5;j++) dab(a.x+(a.u-a.x)*j/5,a.y+(a.v-a.y)*j/5,a.r+.44);
    const neighbours=gates.filter(b=>b!==a).map(b=>({b,d:Math.hypot(b.u-a.u,b.v-a.v)}))
      .filter(v=>v.d<67 && v.d>.1).sort((x,y)=>x.d-y.d);
    let links=0;
    for(const {b,d} of neighbours.slice(0,4)){
      const r=Math.min(a.r,b.r);
      const n=Math.ceil(d*1.25);
      const bend=r<2?Math.min(d*.12,4):0;
      for(const side of [1,-1]){
        const points:number[]=[];
        for(let i=0;i<=n;i++){
          const t=i/n,wave=bend*side*Math.sin(t*Math.PI)/d;
          const x=a.u+(b.u-a.u)*t+(b.v-a.v)*wave;
          const y=a.v+(b.v-a.v)*t-(b.u-a.u)*wave;
          const k=4*(Math.round(y)*width+Math.round(x));
          if(data[k]>100) break;
          if(river>.005 && data[k+1]<90) break;
          if(river>.005 && data[k+1]<175){
            const north=-y-corner.y-.5;
            const channel=Math.sin((x+corner.x+.5)*.014+Math.sin(north*.025+phase)*.38+.13*Math.sin(north*.06));
            if(Math.abs(channel)<river*.93+.022) break;
          }
          points.push(x,y);
        }
        if(points.length<2*(n+1)) continue;
        for(let k=0;k<points.length;k+=2) dab(points[k],points[k+1],r);
        links++;break;
      }
      if(links===2) break;
    }
  }
}

// Physics samples the atlas independently. A visual cache miss never changes
// measured obstacles, even during a seek, a sharp turn or an altitude change.
export function horizon(map:string,atlas:Atlas) {
  const scene=new T.Group(),obstacles:T.Mesh[]=[];
  const {floor,solid,uniforms}=materials(atlas);
  const grass=meadow(uniforms);
  scene.add(grass.mesh);
  const bank=surfaces(atlas);
  const school=whales(atlas.design.flock);school.mesh.visible=false;scene.add(school.mesh);
  const ground=new T.Mesh(new T.PlaneGeometry(2400,2400),floor);
  ground.rotation.x=-Math.PI/2;ground.receiveShadow=true;scene.add(ground);
  const live=new Map<string,{i:number;j:number;draws:Batch[];distant:boolean;compact:boolean}>();
  const simple=new T.MeshLambertMaterial();
  let meadowVisible=false;
  // A temporary display pass for severely frame-limited devices. Leave
  // measured shapes, animated water, optical rendering and the atlas intact.
  function preview(enabled:boolean){
    if(enabled)meadowVisible=grass.mesh.visible;
    grass.mesh.visible=!enabled && meadowVisible;
    for(const row of live.values()){
      const beyond=Math.max(Math.abs(row.i-lastX),Math.abs(row.j-lastY))>1;
      for(const {mesh,shared} of row.draws) {
        mesh.visible=!enabled || !beyond;
        if(!shared)mesh.material=enabled?simple:solid;
      }
    }
  }
  const imprint=uniforms.imprint.value;
  const lastRay=new T.Vector3();
  // Project solids once into a soft distant shadow mask. Sampling along
  // camera rays missed thin crowns and produced repeated stripes. Rasterize
  // overlapping slices in world metres, including across loaded tile seams.
  const shadows=(ray:T.Vector3,clear:boolean,extra?:string)=>{
    const {data,width}=imprint.image;
    if(clear){
      lastRay.copy(ray);
      for(let k=2;k<data.length;k+=4) data[k]=0;
      imprint.needsUpdate=true;
    }
    if(ray.y<=0) return;
    const co=uniforms.corner.value;
    const east=-ray.x/Math.max(.19,ray.y),north=ray.z/Math.max(.19,ray.y);
    for(const {i,j} of extra?[live.get(extra)!]:live.values()){
      for(const b of tile(atlas,i,j).blocks){
        if(b.fork || b.w<.63 || b.d<.63 || b.h<.36 || b.wave) continue;
        const terrain=b.group<0 && b.form==="gem",leaf=b.finish==="leaf";
        const steps=Math.max(1,Math.ceil(b.h*Math.hypot(east,north)/Math.max(.7,Math.min(b.w,b.d)*.55)));
        const cos=Math.cos(b.yaw),sin=Math.sin(b.yaw);
        const square=b.form==="box" || b.form==="roof";
        for(let k=0;k<=steps;k++){
          const f=k/steps,h=b.z+b.h*f;
          const x=b.x-co.x+east*h-.5,y=b.y-co.y+north*h-.5;
          const taper=terrain?1-f*.94:b.form==="cone"?1-f*.84:leaf?.5+2*f*(1-f):1;
          const rx=b.w*.5*taper,ry=b.d*.5*taper,rad=Math.hypot(rx,ry);
          for(let v=Math.max(0,Math.ceil(y-rad));v<=Math.min(width-1,y+rad);v++)
            for(let u=Math.max(0,Math.ceil(x-rad));u<=Math.min(width-1,x+rad);u++){
              const dx=((u-x)*cos+(v-y)*sin)/rx,dy=((v-y)*cos-(u-x)*sin)/ry;
              if(square?Math.max(Math.abs(dx),Math.abs(dy))>1:dx*dx+dy*dy>1) continue;
              const index=4*(v*width+u)+2;
              data[index]=Math.max(data[index],leaf?168:226);
            }
        }
      }
    }
  };
  let lastWater=-1;
  const drawFootprints=(x:number,y:number,water:number,extra?:string)=>{
    lastWater=water;
    const {data,width}=imprint.image;
    if(!extra) {
      data.fill(0);
      // Signed bank field. Positive values keep foundations dry, negative
      // values connect the water below bridges without painting over solids.
      for(let k=1;k<data.length;k+=4) data[k]=128;
    }
    uniforms.corner.value.set((x-2.5)*span,(y-2.5)*span);
    for(const {i,j} of extra?[live.get(extra)!]:live.values()){
      const ox=(i-x+2)*span,oy=(j-y+2)*span;
      const region=tile(atlas,i,j);
      for(const [k,levels] of region.bands) {
        const at=4*((oy+Math.floor(k/span))*width+ox+k%span);
        for(const band of levels)
          data[at]=Math.max(data[at],band.base<.3?255:band.base<5?60:0);
      }
      // Islands follow the actual low structures with a soft radial bank,
      // independent of the rectangular collision raster and contact shadows.
      for(const b of region.blocks){
        if(b.z-b.wave>.35) continue;
        const r=Math.hypot(b.w,b.d)*.5;
        const px=b.x-(x-2.5)*span-.5,py=b.y-(y-2.5)*span-.5;
        // Neighbouring trunks share a bank, instead of each tree standing
        // in the centre of a perfectly round island.
        const margin=b.form==="drum" && b.group<0?10:7;
        const reach=r+margin;
        for(let v=Math.max(0,Math.ceil(py-reach));v<=Math.min(width-1,py+reach);v++)
          for(let u=Math.max(0,Math.ceil(px-reach));u<=Math.min(width-1,px+reach);u++){
            const at=4*(v*width+u)+1;
            const falloff=(reach-Math.sqrt((u-px)**2+(v-py)**2))/margin;
            if(falloff>0) data[at]=Math.max(data[at],Math.min(255,128+127*falloff));
          }
      }
    }
    const doors:Block[]=[];
    if(water>.005) for(const {i,j} of live.values()){
      for(const b of tile(atlas,i,j).blocks) if(b.crossing){
        const x0=b.x-uniforms.corner.value.x-.5,y0=b.y-uniforms.corner.value.y-.5;
        const c=Math.cos(b.yaw),s=Math.sin(b.yaw),reach=b.w*1.52;
        for(let v=Math.max(0,Math.ceil(y0-reach));v<=Math.min(width-1,y0+reach);v++)
          for(let u=Math.max(0,Math.ceil(x0-reach));u<=Math.min(width-1,x0+reach);u++){
            const k=4*(v*width+u);
            if(data[k]>100) continue;
            const along=((u-x0)*c+(v-y0)*s)/b.w,across=((v-y0)*c-(u-x0)*s)/b.w;
            const bend=.095*Math.sin(across*4)*Math.min(1,Math.abs(across));
            const distance=Math.hypot((along-bend)/(.29+.07*Math.abs(across)),across/1.32);
            if(distance>=1.16) continue;
            // Preserve a sloping bank around trunks and piers on the
            // collision grid, even as neighbouring tiles stream in.
            let root=9;
            for(let a=Math.max(v-2,0);a<=Math.min(width-1,v+2);a++)
              for(let z=Math.max(u-2,0);z<=Math.min(width-1,u+2);z++)
                if(data[4*(a*width+z)]>100) root=Math.min(root,(a-v)**2+(z-u)**2);
            if(root<=1) data[k+1]=Math.max(data[k+1],224);
            else data[k+1]=Math.max(root===2?105:0,
              Math.min(data[k+1],Math.max(0,400*(distance-.84))));
          }
      }
    }
    for(const row of live.values()) for(const batch of row.draws)
      for(const b of batch.blocks) if(b.door) doors.push(b);
    if(doors.length) {
      if(extra) for(let k=3;k<data.length;k+=4) data[k]=0;
      paths(data,width,uniforms.corner.value,doors,water,uniforms.phase.value);
    }
    imprint.needsUpdate=true;
  };
  const shapeFor=(b:Block,i:number,j:number)=>{
    if(!b.asset) return;
    const id=bank.resolve(b,i,j);
    return (id && bank.get(id)) || bank.get(b.asset);
  };
  const add=(i:number,j:number,distant=false,compact=false)=>{

    const id=i+","+j;
    if(live.has(id)) return;
    const draws=batches(atlas,i,j,solid,distant,compact,bank.resolve);
    for(const batch of draws) {
      const {mesh,blocks}=batch;
      const shape=shapeFor(blocks[0],i,j);
      if(shape){
        batch.shared=true;
        // New districts may have quite different silhouettes. Fit the full
        // mesh inside the unchanged bounds without stretching it to a box.
        const matrix=new T.Matrix4(),scale=new T.Vector3();
        const [width,depth,height]=shape.size;
        batch.centres=blocks.map((b,k)=>{
          const {scale:ratio,yaw}=fit(b,shape.size);
          const centre=b.z+(b.inverted?b.h-height*ratio*.5:height*ratio*.5);
          const sign=b.inverted?-1:1;
          scale.set(width*ratio,sign*height*ratio,sign*depth*ratio);
          matrix.makeRotationY(yaw).scale(scale).setPosition(b.x,centre,-b.y);
          mesh.setMatrixAt(k,matrix);
          return centre;
        });
        mesh.instanceMatrix.needsUpdate=true;
        mesh.geometry.dispose();
        mesh.geometry=shape.geometry;
        mesh.material=shape.material;
        mesh.computeBoundingSphere();mesh.boundingSphere!.radius+=5;
        batch.paint="";
      }
      scene.add(mesh);obstacles.push(mesh);
    }
    live.set(id,{i,j,draws,distant,compact});
  };
  const drop=(id:string)=>{
    const row=live.get(id);
    if(!row) return;
    for(const {mesh,shared} of row.draws) {
      scene.remove(mesh);
      const k=obstacles.indexOf(mesh);
      if(k!==-1) obstacles.splice(k,1);
      if(!shared) mesh.geometry.dispose();
      mesh.dispose();
    }
    live.delete(id);
  };
  let lastX=Infinity,lastY=Infinity;
  const shade=new T.Color();
  const hand=new T.Object3D();
  let shapeRevision=-1;
  function update(s:State,c:Config,replay=false,quality=2) {
    const x=sector(s.p.x),y=sector(s.p.y);
    bank.focus(x,y,Array.isArray(c.regions)?c.regions:[],replay);
    ground.position.set(x*span,-.008,-y*span);
    // A replay seek needs immediate coverage of the new 3 x 3 neighbourhood.
    // Defer the surrounding ring on first load and on large jumps alike.
    const moved=x!==lastX || y!==lastY;
    // Distance to the tile edge, not its centre. Both sides of a seam must
    // already be detailed on approach. Hysteresis prevents hover churn.
    const distance=(i:number,j:number)=>Math.max(Math.abs(i*span-s.p.x),Math.abs(j*span-s.p.y))-span/2;
    const reach=quality===0?13:quality===1?29:quality===2?62:96;
    for(const [id,row] of live) {
      if(moved && Math.max(Math.abs(row.i-x),Math.abs(row.j-y))>2) {drop(id);continue;}
      const d=distance(row.i,row.j);
      const far=d>reach+(row.distant?0:15);
      const small=far && (quality<2 || d>(row.compact?115:134));
      if(row.distant===far && row.compact===small) continue;
      row.distant=far;row.compact=small;
      for(const {mesh,blocks,shared} of row.draws) {
        mesh.castShadow=mesh.receiveShadow=!far;
        const form=blocks[0].form;
        if(shared || form==="roof" || form==="box") continue;
        const old=mesh.geometry;
        mesh.geometry=geometry(blocks[0],far,small,atlas.design.basins?"basins":atlas.design.spatial);
        mesh.geometry.setAttribute("surfaceKind",old.getAttribute("surfaceKind"));
        old.dispose();
        mesh.computeBoundingSphere();mesh.boundingSphere!.radius+=5;
      }
    }
    lastX=x;lastY=y;
    if(shapeRevision!==bank.revision()){
      shapeRevision=bank.revision();
      // Only replace tiles whose assigned surfaces actually finished loading.
      // An evicted resource must no longer be referenced by a live mesh.
      for(const [id,row] of [...live]){
        if(row.draws.some(batch=>batch.blocks.some(b=>b.asset &&
            shapeFor(b,row.i,row.j)?.geometry!==(batch.shared?batch.mesh.geometry:undefined)))){
          drop(id);add(row.i,row.j,row.distant,row.compact);
        }
      }
      bank.sweep();
    }
    // Fill the near field immediately. Prewarm the far ring in velocity
    // order at one sector per frame. A seek cannot leave an empty floor.
    let best=-Infinity,tx=x,ty=y;
    for(let i=x-2;i<=x+2;i++) for(let j=y-2;j<=y+2;j++){
      if(live.has(i+","+j)) continue;
      if(Math.max(Math.abs(i-x),Math.abs(j-y))<=1) {
        const far=distance(i,j)>reach;
        add(i,j,far,far && quality<2);continue;
      }
      const dx=i*span-s.p.x,dy=j*span-s.p.y;
      const score=(dx*s.v.x+dy*s.v.y)*2-Math.hypot(dx,dy);
      if(score>best){best=score;tx=i;ty=j;}
    }
    if(best>-Infinity) add(tx,ty,true,quality<2 || distance(tx,ty)>115);
    const ray=solar(s.day,uniforms.sunRay.value);
    const changed=moved || lastRay.distanceToSquared(ray)>.000012 || (ray.y>0)!==(lastRay.y>0);
    const extra=best>-Infinity?tx+","+ty:undefined;
    const art=passage(atlas.design,s.p.y);
    const water=c.art?.water??art.water;
    const redraw=moved || water!==lastWater;
    if(redraw || extra) drawFootprints(x,y,water,redraw?undefined:extra);
    if(changed || redraw || extra) shadows(ray,changed || redraw,changed || redraw?undefined:extra);
    school.animate(s,c);
    grass.origin.set(Math.floor(s.p.x/.32),Math.floor(-s.p.y/.32));
    grass.mesh.visible=art.cover>.04 && s.p.z<38;
    const land=c.art?.land;
    const tinted=!!land && /^#[a-f0-9]{6}$/i.test(land);
    floor.color.set(tinted?land:art.ground);
    uniforms.tintLand.value=tinted?.48:0;
    let {foliage=art.foliage}=c.art??{};
    const timber=c.art?.timber;
    const season=c.art?.season;
    let frost=0;
    if(season!==undefined && season>=0 && season<4){
      const phase=(season+(s.armed?s.flight/180:0))%4;
      const colors=["#a6cd4e","#338749","#e79236","#77765f","#a6cd4e"];
      const i=Math.floor(phase),t=phase-i;
      const colour=blend(colors[i],colors[i+1],t*t*(3-2*t));
      foliage=blend(foliage??"#5c9438",colour,.81);
      frost=Math.max(0,1-Math.abs(phase-3)*1.5);
    }
    uniforms.gloss.value=art.gloss;
    uniforms.street.value=art.street??0;
    uniforms.cover.value=art.cover;
    const leafy=!!foliage && /^#[a-f0-9]{6}$/i.test(foliage);
    const woody=!!timber && /^#[a-f0-9]{6}$/i.test(timber);
    if(leafy && foliage) uniforms.foliage.value.set(foliage);
    if(woody) uniforms.timber.value.set(timber);
    uniforms.transfer.value.set(leafy?1:0,woody?1:0);
    uniforms.seconds.value=s.t;
    uniforms.river.value=water;
    uniforms.glow.value=c.art?.glow?1:0;
    uniforms.night.value=1-s.light;
    const clarity=c.weather==="clear"?1:c.weather==="cloud"?.42:.04;
    uniforms.sunPower.value=clarity*s.light*Math.max(0,Math.min(1,8*ray.y));
    uniforms.snow.value=Math.max(frost,s.snow??Number(c.weather==="snow"));
    uniforms.wet.value=s.wet??Number(c.weather==="rain" || c.weather==="storm");
    bank.climate.set(uniforms.wet.value,uniforms.snow.value,uniforms.gloss.value);
    uniforms.ink.value=c.art?.ink??art.ink;
    const tints=c.art?.colors??{};
    const key=JSON.stringify(tints);
    for(const sector of live.values()) for(const batch of sector.draws){
      const {mesh,blocks,animated}=batch;
      if(animated){
        for(const [k,b] of blocks.entries()) if(b.wave || b.hand){
          const dz=b.wave*Math.sin(s.t*.54+b.phase);
          if(b.hand){
            const sign=b.inverted?-1:1;
            const angle=s.day*2*Math.PI/b.hand;
            hand.position.set(b.x,b.z+(b.inverted?b.h:0)+dz,-b.y);
            hand.rotation.set(0,b.yaw,sign*angle+(b.inverted?Math.PI:0),"YXZ");
            hand.translateY(b.h/2);
            hand.scale.set(b.w,b.h,b.d);
            hand.updateMatrix();
            mesh.setMatrixAt(k,hand.matrix);
            continue;
          }
          mesh.instanceMatrix.array[k*16+13]=(batch.centres?.[k]??b.z+b.h*.5)+(b.flow?dz*.5:dz);
          if(b.flow) mesh.instanceMatrix.array[k*16+5]=b.h+dz;
        }
        mesh.instanceMatrix.needsUpdate=true;
      }
      if(key!==batch.paint) {
        batch.paint=key;
        for(const [k,b] of blocks.entries()) {
          const value=b.group<8?tints[b.group]:undefined;
          if(value && /^#[0-9a-f]{6}$/i.test(value)) shade.set(value);
          else if(batch.shared){
            shade.set(0xffffff);
            // Subtle, stable material variation also works when inference is
            // offline. Keep launch landmarks and explicit colour edits intact.
            if(sector.i || sector.j){
              const grain=seedFor(atlas.seed,Math.floor(b.x),Math.floor(b.y))/4294967296;
              shade.setRGB(.9+.1*grain,.94+.04*grain,1-.12*grain);
            }
          }else shade.set(b.color);
          mesh.setColorAt(k,shade);
        }
        if(mesh.instanceColor) mesh.instanceColor.needsUpdate=true;
      }
    }
  }
  const origin=tile(atlas,0,0);
  const destination=atlas.design.next?tile(atlas,0,2).sites:[];
  const world:World={
    map,home:point(),field:{atlas,x:-48,y:-48,w:span,h:span,cells:origin.cells,ceiling:110},
    places:[...origin.sites,...destination.map(s=>({...s,
      name:across(atlas.design,s.name)}))].map((s,i)=>({...s,
        en:/^[a-z]/i.test(s.name)?s.name:"Landmark "+(i+1)})),
    actors:atlas.design.cloudSea?[]:[-1,1].map((sign,i)=>({kind:i?2:0,from:point(1.6*sign,4),to:point(1.6*sign,14),
      speed:.75+.27*i,size:1.8,radius:.37})),
  };
  // A photo is independently checked against the actual rendered instances.
  // Never feed scene identities into the flight worker or the optical model.
  function framed(camera:T.PerspectiveCamera,name:string,actors:T.Object3D[]){
    const place=world.places.find(p=>p.en===name);
    if(!place) return;
    const target=new T.Vector3(place.x,place.z,-place.y);
    const byMesh=new Map<T.Object3D,Block[]>();
    for(const sector of live.values()) for(const {mesh,blocks} of sector.draws)
      if(mesh.visible && mesh.parent) byMesh.set(mesh,blocks);
    if(!Array.from(byMesh.values()).some(blocks=>blocks.some(b=>b.site?.x===place.x && b.site.y===place.y))) return;
    const candidates=[...byMesh.keys(),ground,...actors.filter(a=>a.visible)];
    const ray=new T.Raycaster();
    ray.far=camera.position.distanceTo(target)+place.distance+2;
    // A tilted shutter and a level body scanner do not measure the same
    // surfaces. Sample the seven centre bearings from the actual photo eye.
    const depth:number[]=[];
    let hits=0;
    for(const y of [-.15,0,.15]) for(let i=-3;i<=3;i+=y===0?1:3){
      const x=i*.04;
      ray.setFromCamera(new T.Vector2(x,y),camera);
      const first=ray.intersectObjects(candidates,true)[0];
      if(y===0) depth.push(first?.distance??0);
      if(i%3!==0) continue;
      if(first?.instanceId===undefined) continue;
      const site=byMesh.get(first.object)?.[first.instanceId]?.site;
      if(site?.x===place.x && site.y===place.y)hits++;
    }
    return {name:place.name,hits,depth};
  }
  function dispose(){
    for(const id of live.keys()) drop(id);
    bank.dispose();grass.dispose();imprint.dispose();solid.dispose();simple.dispose();
  }
  return {world,view:{scene,obstacles,stream:{bank,update,preview,framed,dispose,count:()=>live.size}}};
}
