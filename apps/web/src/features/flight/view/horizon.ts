import * as T from "three";
import {step,surface,width} from "../world/terrain";
import {canopyPotential,phase as yearPhase} from "../world/geography";
import {fit,surfaces} from "../world/neural";
import {contour,shell,sweep,textile,weave} from "../world/appearance";
import {paint,type WindowSpec} from "./ground";
import type {Request} from "./growth";
import {sculpt,prefill,type Decoded} from "../world/solid";
import {across,blend,finishes,passage,sector,seedFor,span,tile,type Atlas,type Block} from "../world/atlas";
import type {Config,State,World} from "../control/pilot";
import {pasture,point} from "../world/space";
import {canopy,foliage,fork,gable,meadow,ridge,solar,spruce} from "../world/landscape";

// A moving rectangular shadow cutoff reads as a dark stripe across a valley.
// Fade only the direct shadow near the outer edge of the orthographic map.
const sunlight=T.ShaderChunk.lights_fragment_begin.replace(
  "directionalLightShadow.shadowIntensity",
  `directionalLightShadow.shadowIntensity*(1.-smoothstep(.34,.49,
    max(abs(vDirectionalShadowCoord[ i ].x-.5),abs(vDirectionalShadowCoord[ i ].y-.5))))`,
);

// The same uniforms are shared across resident tiles. Patterns are anchored
// in world metres, including at the join between two independently built tiles.
function materials(a:Atlas) {
  const art=a.design;
  // A metre-per-texel footprint follows the loaded window. The origin moves
  // with the texture, so shoreline clearance and contact shading never scroll.
  const size=span*5;
  const imprint=new T.DataTexture(new Uint8Array(size*size*4),size,size,T.RGBAFormat);
  imprint.minFilter=imprint.magFilter=T.LinearFilter;
  const learned=!!art.learned && !art.wilderness;
  const make=art.detail?weave:textile;
  const glaze=learned && art.detail && [art,art.next].some(d=>d?.motifs.some(m=>m.parts.some(p=>p[9]==="glaze")));
  const cloth=learned?{
    ...(glaze?{glazeMap:{value:weave("blue_floor_tiles_01","terracotta_floor_tiles",a.seed)}}:{}),
    meadowMap:{value:make("sparse_grass","brown_mud_leaves_01",a.seed)},
    walkMap:{value:make("brushed_concrete","brick_gravel",a.seed)},
    wallMap:{value:art.detail && art.cover>.44?weave("brick_moss_001","byzantine_stone_wall",a.seed):make("brick_pavement_03","byzantine_stone_wall",a.seed)},
    woodMap:{value:make("old_wood_floor","old_wood_floor",a.seed)},
  }:undefined;
  const uniforms={
    ...cloth,
    imprint:{value:imprint},corner:{value:new T.Vector2()},extent:{value:size},
    sunRay:{value:new T.Vector3()},sunPower:{value:0},
    seconds:{value:0},night:{value:0},snow:{value:0},wet:{value:0},
    foliage:{value:new T.Color()},timber:{value:new T.Color()},transfer:{value:new T.Vector2()},
    street:{value:art.street??0},cover:{value:art.cover},ink:{value:art.ink},channels:{value:new T.Vector2(art.water,art.next?.water??art.water)},accent:{value:new T.Color(art.accent)},
    landscape:{value:art.landform??0},mist:{value:art.cloudSea?1:0},canopyCover:{value:canopyPotential(art.earth,art.cover)},
    glow:{value:0},tintLand:{value:0},phase:{value:(a.seed%8191)/115},gloss:{value:art.gloss},
  };
  const grain=`
    uniform float seconds, phase, night, snow, wet, ink, gloss, glow, cover, mist, street, landscape;
    uniform vec3 accent,foliage,timber,sunRay;
    uniform float sunPower,canopyCover;
    uniform vec2 transfer,channels;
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
  floor.customProgramCacheKey=()=>learned?"meadow":"land";
  floor.onBeforeCompile=s=>{
    Object.assign(s.uniforms,uniforms);
    s.vertexShader="varying vec3 worldSpot;\n"+s.vertexShader.replace("#include <begin_vertex>",`
      #include <begin_vertex>
      worldSpot=(modelMatrix*vec4(position,1.)).xyz;
    `);
    s.fragmentShader=(learned?"uniform sampler2D meadowMap,walkMap;\n":"")+"uniform sampler2D imprint; uniform vec2 corner; uniform float extent,tintLand;\n"+grain+s.fragmentShader.replace("#include <color_fragment>",`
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
      float river=mix(channels.x,channels.y,smoothstep(${span.toFixed(1)},${(span*2).toFixed(1)},-land.y));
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
      ${learned?`
      // Stationary metre-scale coordinates and filtered octaves across tile edges.
      vec4 turf=texture2D(meadowMap,land*.19);
      turf=mix(turf,texture2D(meadowMap,vec2(-land.y,land.x)*.47),.36);
      vec4 pavement=texture2D(walkMap,land*.23);
      vec4 groundSample=mix(turf,pavement,max(walk,paved*min(1.,street*4.)));
      float groundAmount=closeup*(1.-snow)*(1.-water);
      diffuseColor.rgb*=mix(vec3(1.),clamp(groundSample.rgb*2.,.41,1.68),groundAmount*.83);
      `:""}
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
      ${learned?"roughnessFactor=mix(roughnessFactor,clamp(groundSample.a,.32,.97),.44*groundAmount*(1.-wet));":""}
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
  solid.customProgramCacheKey=()=>glaze?"porcelain":learned?"grain":"structure";
  solid.onBeforeCompile=s=>{
    Object.assign(s.uniforms,uniforms);
    if(art.landform)s.fragmentShader=s.fragmentShader.replace("#include <lights_fragment_begin>",sunlight);
    const facade=(glaze?"varying vec3 localSpot; varying vec3 localAxis;\n":"")+"varying vec4 panes; varying vec3 recess; varying float sprig;\n";
    s.vertexShader=facade+"uniform float seconds,landscape,canopyCover; varying vec3 worldSpot; varying float finish; varying vec2 panel; attribute float surfaceKind;\n"+s.vertexShader.replace(
      "#include <begin_vertex>",`
        #include <begin_vertex>
        finish=surfaceKind;
        vec3 axis=abs(normal);
        vec3 metres=position*vec3(length(instanceMatrix[0].xyz),length(instanceMatrix[1].xyz),length(instanceMatrix[2].xyz));
        ${glaze?"localSpot=metres; localAxis=normal;":""}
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
          if(landscape>0.){
            // Vary the height of the first live whorl, taper and branch tips
            // per stand and tree without extra meshes or a change in bounds.
            float gap=sin(dot(origin.xz,vec2(.081,.126))+.49*sin(seed*8.1));
            float growth=sin(seed*3.74);
            transformed.xz*=.84+.14*growth+.15*gap*(1.-crown)+.14*tier*reach;
            transformed.y+=.105*(1.+gap)*(1.-crown)+.083*branch*reach*(1.-crown);
            // Flat-topped wet canopies spread into gaps. Keep the lower
            // whorl attached to the fork even under gusts and LOD changes.
            transformed.xz*=1.+.42*canopyCover;
            transformed.y=mix(transformed.y,.90*position.y+.03*branch*reach,canopyCover);
          }
          transformed.xz+=lightGap*.055*crown*crown;
          transformed.y+=.21*sunward*crown*(1.-crown);
          transformed.y=clamp(transformed.y,-.5,.5);
          transformed.xz+=vec2(.018,.009)*gust*crown;
          transformed.xz*=min(1.,.487/max(.001,length(transformed.xz)));
          sprig=clamp(.19+.47*reach+.31*crown+.12*branch,0.,1.);
          worldSpot=(modelMatrix*instanceMatrix*vec4(transformed,1.)).xyz;
        }
      `);
    s.fragmentShader=(glaze?"uniform sampler2D glazeMap;\n":"")+(learned?"uniform sampler2D wallMap,woodMap;\n":"")+grain+facade+"varying float finish; varying vec2 panel;\n"+s.fragmentShader.replace("#include <color_fragment>",`
      #include <color_fragment>
      vec2 uvM=panel;
      float nearWeight=1.-smoothstep(13.,70.,length(vViewPosition));
      float shine=step(.5,finish)*(1.-step(4.5,finish));
      ${learned?`
      vec4 samples=vec4(.5);
      float amount=0.;
      ${glaze?`
      if(finish>11.5) {
        // Blend object-space projections on curved walls. A handle and
        // its body share the same firing marks, even when the pot floats.
        vec3 blendAxis=pow(abs(localAxis),vec3(4.));
        blendAxis/=max(.0001,dot(blendAxis,vec3(1.)));
        vec3 uv=localSpot*.67;
        samples=texture2D(glazeMap,uv.zy)*blendAxis.x+
                texture2D(glazeMap,uv.xz)*blendAxis.y+
                texture2D(glazeMap,uv.xy)*blendAxis.z;
        // Ceramic glaze uses the fine variation, not the grout pattern
        // of the training tiles. Cap the influence of deep seams.
        samples=clamp(samples,vec4(.36),vec4(.68));
        amount=nearWeight*.066;
      }else`:""}
      if(abs(finish-7.)<.25){
        samples=texture2D(woodMap,uvM*vec2(.56,.33));
        amount=nearWeight*.9;
      }else if(abs(finish-6.)<.25 || abs(finish)<.25){
        samples=texture2D(wallMap,uvM*.32);
        amount=nearWeight*(finish>5.?.91:.29);
      }
      diffuseColor.rgb*=mix(vec3(1.),clamp(samples.rgb*2.,.48,1.58),amount);
      `:""}
      float patina=brush(uvM*1.2)*.7+.3*brush(uvM*7.);
      if(finish>11.5){
        diffuseColor.rgb*=1.045;
      } else if(finish>9.5){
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
        if(landscape>0.){
          vec3 needles=mix(vec3(.008,.041,.029),vec3(.077,.174,.085),lightness);
          needles*=mix(vec3(.78,.83,1.04),vec3(1.21,1.16,.86),stand);
          leaf=mix(needles,leaf,max(transfer.x*.66,.57*canopyCover));
          float branchUp=normalize(cross(dFdx(worldSpot),dFdy(worldSpot))).y;
          float powder=smoothstep(.48,.86,snow*(.25*cluster+.22*stipple+.31*sprig+.36*branchUp));
          leaf=mix(leaf,vec3(.65,.79,.94),powder);
        }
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
      diffuseColor.rgb*=finish>11.5?1.-wet*.03:1.-wet*.19+.12*(patina-.5);
    `).replace("#include <roughnessmap_fragment>",`
      #include <roughnessmap_fragment>
      roughnessFactor=mix(.94-.48*gloss,.18,shine);
      ${learned?"roughnessFactor=mix(roughnessFactor,clamp(samples.a,.22,.98),amount*.62);":""}
      if(finish>11.5) roughnessFactor=.16${glaze?"+.115*samples.a":""};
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
      if(finish>11.5 || abs(finish-3.)<.25) {
        // Approximate broad sky reflections with the scene's sun and
        // horizon. Narrow direct highlights still come from the PBR pass.
        vec3 eye=normalize(vViewPosition);
        vec3 ray=inverseTransformDirection(reflect(-eye,normal),viewMatrix);
        float rim=pow(1.-clamp(dot(normal,eye),0.,1.),4.);
        float sky=smoothstep(-.07,.2,ray.y);
        float band=exp(-abs(ray.y-.1)*8.);
        vec3 tint=finish>11.5?vec3(1.):mix(vec3(.58),diffuseColor.rgb,.74);
        vec3 light=mix(vec3(.036,.04,.023),vec3(.31,.47,.72),sky)+
          vec3(.85,.76,.59)*band+vec3(1.,.76,.51)*pow(max(0.,dot(ray,sunRay)),38.)*sunPower;
        totalEmissiveRadiance+=tint*light*(.08+.92*(1.-night))*((finish>11.5?.085:.36)+.48*rim);
      }
      if(finish>9.5 && finish<11.5) totalEmissiveRadiance+=diffuseColor.rgb*(.38+.19*night);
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
  return {floor,solid,uniforms,cloth};
}

function crown(b:Block){
  return b.finish==="leaf" && (b.form==="cone" || b.form==="orb") &&
    (b.group<0 || (b.h>.58*b.w && b.d>.58*b.w));
}
const rockType=(b:Block)=>seedFor(3541,Math.round(b.x*10),Math.round(b.y*10))%65536;
function geometry(a:Atlas,b:Block,j:number,distant:boolean,compact:boolean) {
  const district=j>=2?a.design.next??a.design:a.design;
  const variant=district.learned?seedFor(a.seed,Math.floor(b.x),Math.floor(b.y)):undefined;
  const spatial=a.design.basins?"basins":a.design.spatial;
  const form=b.form;
  if(b.fork) return fork(distant,b.tree);
  if(b.solid)return sculpt(b.solid,variant??0,
    b.hint && b.contour?contour(b.contour,variant??0,b.hint):undefined,compact);
  if(b.contour)return shell(contour(b.contour,variant??0,b.hint),b.contour!=="sculpture",compact);
  if(crown(b)){
    if(b.tree)return foliage(b.tree,b.strain??0,distant,compact);
    if(a.design.landform && form==="cone")return spruce(distant,compact);
    const type=form==="cone"?"pine":b.sapling?"shrub":"tree";
    return canopy(form==="cone",distant || b.sapling===true,compact || (distant && !!b.sapling),
      variant!==undefined && !a.design.landform?contour(type,variant):undefined);
  }
  if((b.group<0 || b.crag) && form==="gem") return ridge(distant,rockType(b),compact,!!b.crag,spatial);
  switch(form) {
    case "pod":return sweep(form,distant,contour("sculpture",variant??0,b.hint));
    case "arm":case "arch":case "coil":case "curl":case "flare":return sweep(form,distant);
    case "hoop":return new T.TorusGeometry(.5,.054,distant?7:16,distant?32:96);
    case "taper":return new T.CylinderGeometry(.26,.5,1,distant?16:48);
    case "cone":return new T.ConeGeometry(.5,1,distant?7:12);
    case "drum":return new T.CylinderGeometry(.5,.5,1,distant?8:18);
    case "orb":return new T.SphereGeometry(.5,distant?12:24,distant?8:16);
    case "gem":return new T.IcosahedronGeometry(.5,distant?0:1);
    case "roof":return gable();
    default:return new T.BoxGeometry();
  }
}
// A change of visibility tier often doesn't alter a mesh at all. A roof
// has one shape, a neural object two, and only terrain and crowns need three.
function detailKey(b:Block,far:boolean,small:boolean){
  if(b.contour || b.solid)return Number(small);
  if(crown(b) || b.form==="gem" && (b.crag || b.group<0))return small?2:Number(far);
  if(b.form==="roof" || b.form==="box" && !b.fork)return 0;
  return Number(far);
}
type Batch={level:number;mesh:T.InstancedMesh;blocks:Block[];animated:boolean;paint:string;shared?:boolean;centres?:number[]};
function* batches(a:Atlas,i:number,j:number,material:T.Material,distant:boolean,compact:boolean,
                 resolve:ReturnType<typeof surfaces>["resolve"]):Generator<Batch> {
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
    const key=b.asset?resolve(b,i,j)??b.asset:b.form==="pod"?"pod:"+b.group:b.solid?"volume:"+index:b.contour?b.contour+index:
      b.tree && b.sapling?"canopy:"+b.tree:b.sapling?"young"+b.form:b.fork?"fork"+(b.tree??""):crown(b)?"crown"+b.form:
      b.crag?"crag"+rockType(b):b.group<0 && b.form==="gem"?"terrain"+rockType(b):b.form;
    const rows=shapes.get(key)??[];
    rows.push(b);shapes.set(key,rows);
  }
  const transform=new T.Object3D(),color=new T.Color();
  for(const blocks of shapes.values()){
    const terrain=blocks[0].group<0 && blocks[0].form==="gem";
    // Each instanced stand inherits one profile. Its seed stays fixed when
    // a sector is evicted, streamed back in, or switches level of detail.
    const geometryForTile=geometry(a,blocks[0],j,distant,compact);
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
      codes[k]=b.flow?(b.flow===1?10:11):b.form==="roof"?9:terrain?8:b.leaded?-2:b.finish==="glaze"?12:b.finish==="glass" && (b.form!=="box" || b.contour)?-1:finishes.indexOf(b.finish);
      animated ||= b.wave!==0 || !!b.hand;
    }
    geometryForTile.setAttribute("surfaceKind",new T.InstancedBufferAttribute(codes,1));
    mesh.castShadow=mesh.receiveShadow=!distant;
    mesh.computeBoundingSphere();
    mesh.boundingSphere!.radius+=5;
    yield {mesh,blocks,animated,paint:"{}",level:detailKey(blocks[0],distant,compact)};
  }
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
// Retain the last crossing for reversals. An early turn cancels demand,
// not the current world. Only an exact address, water and sun match can
// become visible. At most one prediction runs at a time.
function forecast(atlas:Atlas,imprint:T.DataTexture,corner:T.Vector2){
  type Mask={spec:WindowSpec;data:Uint8Array};
  let active:WindowSpec|undefined,job:WindowSpec|undefined,worker:Worker|undefined;
  const ready:Mask[]=[];
  const valid=(a:WindowSpec,b:WindowSpec)=>a.x===b.x && a.y===b.y &&
    a.south===b.south && a.north===b.north && (a.ray.y>0)===(b.ray.y>0) &&
    (a.ray.x-b.ray.x)**2+(a.ray.y-b.ray.y)**2+(a.ray.z-b.ray.z)**2<=.000012;
  const remember=(spec:WindowSpec,data:Uint8Array)=>{
    ready.unshift({spec,data});
    if(ready.length>4)ready.pop();
  };
  const stop=()=>{worker?.terminate();worker=undefined;job=undefined;ready.length=0;};
  if(typeof window!=="undefined" && typeof Worker!=="undefined"){
    try{
      worker=new Worker(new URL("./growth.ts",import.meta.url),{type:"module"});
      worker.onerror=stop;
      worker.onmessageerror=stop;
      worker.onmessage=({data}:MessageEvent<{mask?:Uint8Array;shape?:Decoded;done?:boolean}>)=>{
        if(!job)return;
        if(data.mask)remember(job,data.mask);
        if(data.shape)prefill(data.shape);
        if(data.done)job=undefined;
      };
    }catch{stop();}
  }
  let first=true;
  const request=(spec:WindowSpec,x:number,y:number)=>{
    if(!worker || job || ready.some(item=>valid(item.spec,spec)))return;
    job=spec;
    try{
      worker.postMessage({atlas:first?atlas:undefined,spec,from:[x,y]} satisfies Request);
      first=false;
    }catch{stop();}
  };
  function update(spec:WindowSpec,s:State,replay:boolean){
    const {x,y}=spec;
    if(!active || !valid(active,spec)){
      let data=ready.find(item=>valid(item.spec,spec))?.data;
      if(!data){
        // A 96 m shift leaves at least 144 m of overlap around the pilot.
        // Keep sampling that mask in its original world coordinates while
        // the worker catches up. Never show a previous mask after a seek.
        if(worker && active && !replay && Math.max(Math.abs(active.x-x),Math.abs(active.y-y))<=1 &&
            active.south===spec.south && active.north===spec.north && (active.ray.y>0)===(spec.ray.y>0)){
          request(spec,active.x,active.y);
          return;
        }
        data=paint(atlas,spec);
        remember(spec,data);
      }
      imprint.image.data.set(data);
      corner.set((x-2.5)*span,(y-2.5)*span);
      imprint.needsUpdate=true;
      active=spec;
    }
    if(!worker || job || replay)return;
    for(const seconds of [1,2,4]){
      const i=sector(s.p.x+s.v.x*seconds),j=sector(s.p.y+s.v.y*seconds);
      if(i===x && j===y)continue;
      const next={...spec,x:i,y:j};
      request(next,x,y);
      // A prediction can also be used for CPU geometry once all neural
      // previews have arrived. Never wait for it on the render thread.
      if(!job && worker)return next;
      break;
    }
  }
  return {update,stop};
}


// Visible and physical vertices have a shared two-metre lattice. Keep the far
// ring out of the obstacle cache; build a bounded number of meshes per frame.
function terrainView(a:Atlas,scene:T.Group,uniforms:ReturnType<typeof materials>["uniforms"]){
  const material=new T.MeshStandardMaterial({roughness:.87});
  material.onBeforeCompile=s=>{
    s.fragmentShader=s.fragmentShader.replace("#include <lights_fragment_begin>",sunlight);
    Object.assign(s.uniforms,uniforms,{shoreline:{value:Number(!!a.design.coast)},barren:{value:Number(!!a.design.dry)}});
    s.vertexShader=`
      attribute vec4 basin; attribute float crops; varying float farm; varying vec4 flow; varying vec3 atlasPoint,atlasNormal;
    `+s.vertexShader.replace("#include <begin_vertex>",`
      #include <begin_vertex>
      atlasPoint=position; atlasNormal=normal; flow=basin; farm=crops;
      transformed.y*=1.-smoothstep(316.,376.,length(cameraPosition.xz-position.xz));
    `);
    s.fragmentShader=`
      uniform float shoreline; varying float farm; varying vec4 flow;varying vec3 atlasPoint,atlasNormal;
      uniform float snow,wet,seconds,barren,cover,phase,night,sunPower,extent,canopyCover;
      uniform sampler2D imprint;
      uniform vec2 corner,channels;
      uniform vec3 sunRay;
      float hashLand(vec2 p){
        vec3 q=fract(vec3(p.xyx)*vec3(.1031,.1030,.0973));q+=dot(q,q.yzx+33.33);
        return fract((q.x+q.y)*q.z);
      }
      float noiseLand(vec2 p){
        vec2 u=fract(p),v=floor(p);u=u*u*(3.-2.*u);
        return mix(mix(hashLand(v),hashLand(v+vec2(1,0)),u.x),
          mix(hashLand(v+vec2(0,1)),hashLand(v+1.),u.x),u.y);
      }
      float stoneNoise(vec3 p,vec3 weights){
        return dot(weights,vec3(noiseLand(p.zy),noiseLand(p.xz),noiseLand(p.xy)));
      }
    `+s.fragmentShader.replace("#include <color_fragment>",`
      vec3 P=atlasPoint;
      vec3 n=normalize(atlasNormal);
      vec3 axes=n*n;axes*=axes;axes/=dot(axes,vec3(1.));
      // Suppress frequencies that no longer fit into a pixel on a receding
      // slope. Keep the raw height channels for the normal calculation.
      float footprint=max(length(dFdx(P)),length(dFdy(P)));
      float rock=stoneNoise(P*.102+phase,axes);
      float fractureHeight=stoneNoise(P*.51+rock*2.5,axes);
      vec4 heights=vec4(rock,fractureHeight,stoneNoise(P*1.86+fractureHeight,axes),stoneNoise(P*7.7,axes));
      vec4 visible=1.-smoothstep(vec4(.22),vec4(.85),footprint*vec4(.102,.61,2.15,7.7));
      vec4 weights=visible*vec4(.49,.43,.37,.36);
      float fault=mix(.5,fractureHeight,visible.y);
      float veins=mix(.5,heights.z,visible.z);
      float grain=dot(heights-.5,weights);
      vec3 facet=normalize(cross(dFdx(P),dFdy(P)));
      float steep=1.-mix(n.y,abs(facet.y),.23);
      float cliffs=smoothstep(.105,.34,steep+.32*grain+P.y*.0013);
      float seam=P.y*1.68+.17*P.x-.075*P.z+fractureHeight*1.8+heights.z*.46;
      float band=sin(seam)*(1.-smoothstep(.45,3.,fwidth(seam)));
      float fracture=abs(veins-.42);
      float strata=(.77+.31*grain+.075*band+.18*smoothstep(.01,.13,fracture));
      vec3 granite=mix(vec3(.067,.076,.10),vec3(.27,.224,.18),rock);
      vec3 basalt=mix(granite,mix(vec3(.21,.053,.022),vec3(.67,.25,.098),rock),barren);
      float grove=smoothstep(.25,.77,flow.x+.24*grain+.27*(cover-.38));
      vec3 turf=mix(vec3(.28,.25,.085),vec3(.025,.096,.034),grove);
      turf=mix(turf,mix(vec3(.065,.094,.023),vec3(.009,.040,.016),grove),canopyCover*smoothstep(.05,.40,flow.x));
      vec3 dirt=mix(turf,mix(vec3(.38,.165,.057),vec3(.68,.411,.17),fault),barren);
      // Restrict rock fractures to exposed geology. On soil use hummocks,
      // fine blades and sun-bleached patches, never stone contour rings.
      float grassland=(1.-barren)*(1.-snow)*(1.-cliffs)*smoothstep(.03,.09,cover);
      float meadowPatch=noiseLand(P.xz*.31+phase)*.53+.47*noiseLand(P.xz*1.37);
      float blades=noiseLand(P.xz*vec2(18.,11.))-.5;
      float fleck=blades*(1.-smoothstep(.036,.12,footprint));
      vec3 pasture=mix(vec3(.082,.142,.028),vec3(.351,.364,.088),meadowPatch);
      dirt=mix(dirt,pasture*(.96+.32*fleck),grassland*(1.-.83*grove));
      vec3 groundAlbedo=mix(mix(dirt,granite,snow),basalt,cliffs)
        *mix(strata,1.,grassland)*(.96+grain*.61);
      // Snow collects in sheltered bowls and on ledges; retain exposed ribs.
      float deposit=clamp(flow.z-1.,-.85,1.25);
      float accumulation=snow+.19*flow.w+.19*deposit-.97*steep+.43*grain${a.design.earth?"":"-.065*n.x"};
      float ice=smoothstep(.68,.88,accumulation)*smoothstep(.01,.38,snow);
      float sheen=smoothstep(.07,.44,dot(n,sunRay));
      vec3 powder=mix(vec3(.50,.65,.86),vec3(.99,.948,.87),sheen);
      groundAlbedo=mix(groundAlbedo,powder*(.985+.12*grain+.05*deposit),ice);
      vec2 cell=(vec2(P.x,-P.z)-corner)/extent;
      vec3 mark=texture2D(imprint,cell).rgb;
      float inside=1.-smoothstep(.30,.49,max(abs(cell.x-.5),abs(cell.y-.5)));
      float dark=(.29*mark.r+.48*mark.b*sunPower*smoothstep(25.,64.,length(vViewPosition)))*inside;
      groundAlbedo*=1.-.19*grove-.055*max(deposit,0.)-dark;
      // Field divisions and furrows share world coordinates even when the
      // origin of the visible tile window moves. Fade fine detail at distance.
      if(farm>.01){
        vec2 grid=mat2(.96,.28,-.28,.96)*P.xz+vec2(phase,0.);
        vec2 lot=grid/vec2(53.,39.);
        float crop=hashLand(floor(lot));
        vec2 boundary=abs(fract(lot)-.5);
        float margin=1.-smoothstep(.458,.49,max(boundary.x,boundary.y));
        float furrow=(crop>.5?grid.x:grid.y)*8.2;
        float lines=cos(furrow)*.119*(1.-smoothstep(.64,3.14,fwidth(furrow)));
        vec3 harvest=mix(vec3(.076,.185,.025),vec3(.8,.53,.107),crop);
        harvest=mix(vec3(.29,.20,.077),harvest*(.89+lines+.37*grain),margin);
        groundAlbedo=mix(groundAlbedo,harvest,smoothstep(.29,.73,farm)*(1.-ice));
      }
      float bank=flow.y+.64*(fault-.5)+.17*(veins-.5);
      float stream=abs(bank);
      float riverWidth=clamp(channels.x*1.7+.46,.46,1.32);
      float water=smoothstep(0.,.05,channels.x)*(1.-smoothstep(1.,1.25+.4*rock,stream/riverWidth));
      groundAlbedo=mix(groundAlbedo,turf,.68*barren*grove*(1.-smoothstep(6.,18.,stream)));
      if(shoreline>.5){
        groundAlbedo=mix(groundAlbedo,vec3(.69,.52,.29)*(.91+.46*grain),1.-smoothstep(2.,8.,bank));
        water=1.-smoothstep(-.45,.38,bank);
      }
      vec2 ripples=P.xz*vec2(3.,1.3)+vec2(0.,seconds*1.6);
      float ripple=mix(noiseLand(ripples*.26),noiseLand(ripples),.78*(1.-smoothstep(.12,.45,footprint)));
      vec3 current=mix(vec3(.012,.086,.13),vec3(.08,.28,.31),ripple);
      current+=.19*smoothstep(.72,1.,ripple)*smoothstep(.47,.92,stream);
      if(shoreline>.5){
        current=mix(current,vec3(.015,.094,.185),smoothstep(1.,30.,-bank)*.87);
        current+=vec3(.72,.91,.95)*smoothstep(.6,.93,ripple)*(1.-smoothstep(.1,4.,stream));
      }
      groundAlbedo=mix(groundAlbedo,current,water);
      diffuseColor.rgb=groundAlbedo*(1.-.21*wet);
    `).replace("#include <normal_fragment_maps>",`
      #include <normal_fragment_maps>
      vec3 geoX=dFdx(vViewPosition),geoY=dFdy(vViewPosition);
      vec3 rx=cross(geoY,normal),ry=cross(normal,geoX);
      float det=dot(geoX,rx);
      // Differentiate only the height samples. Taking derivatives of the
      // screen-space mask itself produced bright flecks at grazing angles.
      vec4 bump=weights*vec4(1.,.85,.5,.16);
      float chip=(.24*cliffs+.058)*(1.-ice*.82)*(1.-water*.92);
      vec3 slope=dot(dFdx(heights),bump)*rx+dot(dFdy(heights),bump)*ry;
      normal=normalize(normal+sign(det)*chip*slope/max(.00001,abs(det)));
    `).replace("#include <emissivemap_fragment>",`
      #include <emissivemap_fragment>
      float dusk=(1.-smoothstep(.05,.49,sunRay.y))*smoothstep(-.13,.09,sunRay.y);
      float rim=smoothstep(-.06,.68,dot(n,sunRay))*smoothstep(9.,51.,P.y);
      totalEmissiveRadiance+=(1.-night)*groundAlbedo*(
        vec3(.039,.084,.17)*(1.-sheen)*.8+vec3(.83,.32,.088)*rim*dusk);
    `);
  };
  const live=new Map<number,T.Mesh<T.BufferGeometry,T.MeshStandardMaterial>>();
  const triangles:number[]=[];
  for(let v=0;v<width-1;v++)for(let u=0;u<width-1;u++){
    const k=v*width+u;
    triangles.push(k,k+1,k+width,k+1,k+width+1,k+width);
  }
  function add(i:number,j:number,near:boolean){
    const x=i*span,y=j*span;
    const data=(near?tile(a,i,j).terrain:undefined)??surface(a.seed,a.design,x,y);
    const geometry=new T.BufferGeometry(),points=new Float32Array(width*width*3),basin=new Float32Array(width*width*4);
    for(let v=0;v<width;v++)for(let u=0;u<width;u++){
      const k=v*width+u;
      points[k*3]=x+step*u-48;points[k*3+1]=data.height[k];points[k*3+2]=48-y-step*v;
      basin[k*4]=data.canopy[k];basin[k*4+1]=data.channel[k];
      basin[k*4+2]=data.snow[k];basin[k*4+3]=data.ice[k];
    }
    geometry.setIndex(triangles);
    geometry.setAttribute("position",new T.BufferAttribute(points,3));
    geometry.setAttribute("normal",new T.BufferAttribute(data.normal,3));
    geometry.setAttribute("crops",new T.BufferAttribute(data.fields,1));
    geometry.setAttribute("basin",new T.BufferAttribute(basin,4));
    const mesh=new T.Mesh(geometry,material);
    mesh.receiveShadow=true;
    mesh.userData.i=i;mesh.userData.j=j;
    live.set(i*65536+j,mesh);scene.add(mesh);
  }
  let ready=false,lastX=Infinity,lastY=Infinity;
  function update(x:number,y:number) {
    if(ready && lastX===x && lastY===y)return;
    if(lastX!==x || lastY!==y)for(const [id,mesh] of live){
      const d=Math.max(Math.abs(mesh.userData.i-x),Math.abs(mesh.userData.j-y));
      if(d>4){scene.remove(mesh);mesh.geometry.dispose();live.delete(id);}
      else mesh.castShadow=d<2;
    }
    lastX=x;lastY=y;ready=false;
    let budget=1;
    for(let r=0;r<=4;r++)for(let dx=-r;dx<=r;dx++)for(let dy=-r;dy<=r;dy++){
      if(Math.max(Math.abs(dx),Math.abs(dy))!==r)continue;
      const i=x+dx,j=y+dy,id=i*65536+j;
      if(live.has(id) || (!a.design.wilderness && !i && !j))continue;
      if(r>1 && budget--<=0)return;
      add(i,j,r<2);
      live.get(id)!.castShadow=r<2;
    }
    ready=true;
  }
  function dispose(){
    for(const mesh of live.values()){scene.remove(mesh);mesh.geometry.dispose();}
    live.clear();material.dispose();
  }
  return {update,dispose,live};
}

export function horizon(map:string,atlas:Atlas) {
  const scene=new T.Group(),obstacles:T.Mesh[]=[];
  const {floor,solid,uniforms,cloth}=materials(atlas);
  const grass=meadow(uniforms,!!atlas.design.landform);
  scene.add(grass.mesh);
  const bank=surfaces(atlas);
  const school=whales(atlas.design.flock);school.mesh.visible=false;scene.add(school.mesh);
  const terrain=atlas.design.landform?terrainView(atlas,scene,uniforms):undefined;
  const ground=new T.Mesh(new T.PlaneGeometry(2400,2400),floor);
  ground.rotation.x=-Math.PI/2;ground.receiveShadow=true;scene.add(ground);
  const live=new Map<string,{i:number;j:number;draws:Batch[];distant:boolean;compact:boolean;pending?:boolean}>();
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
  const masks=forecast(atlas,imprint,uniforms.corner.value);
  // CPU-only assembly of the entering strip. Do not attach speculative
  // meshes to the scene, ray tests or collision grid. Downloadable surfaces
  // have their own region assignment and lifetime, resolved only on entry.
  const cached=new Map<string,Batch[]>();
  let preparing:{id:string;source:Generator<Batch>;draws:Batch[]}|undefined;
  const deferred=new Set<string>();
  const dynamic=[atlas.design,atlas.design.next].some(d=>d?.motifs.some(m=>m.asset));
  function warm(x:number,y:number,next:WindowSpec){
    const strip:string[]=[];
    for(let i=next.x-2;i<=next.x+2;i++)for(let j=next.y-2;j<=next.y+2;j++){
      if(Math.max(Math.abs(i-x),Math.abs(j-y))<=2)continue;
      strip.push(i+","+j);
    }
    // A diagonal crossing adds nine tiles. Reuse the inner square and
    // release obsolete CPU meshes. GPU buffers are created only on draw.
    for(const key of cached.keys())if(!strip.includes(key))cached.delete(key);
    for(const key of deferred)if(!strip.includes(key))deferred.delete(key);
    if(preparing && !strip.includes(preparing.id))preparing=undefined;
    const until=performance.now()+1.2;
    for(let steps=0;steps<4;steps++){
      if(!preparing){
        const id=strip.find(k=>!cached.has(k) && !deferred.has(k));
        if(id===undefined)break;
        const [i,j]=id.split(",").map(Number);
        // Asset assignments can change before entry. Resolve those on
        // arrival. Budget even the lookup, which may create the whole tile.
        if(dynamic && tile(atlas,i,j).blocks.some(b=>b.asset)){
          deferred.add(id);
          if(performance.now()>=until)break;
          continue;
        }
        preparing={id,draws:[],source:batches(atlas,i,j,solid,true,true,bank.resolve)};
      }
      const batch=preparing.source.next();
      if(batch.done){
        cached.set(preparing.id,preparing.draws);preparing=undefined;
      }else preparing.draws.push(batch.value);
      if(performance.now()>=until)break;
    }
  }
  const shapeFor=(b:Block,i:number,j:number)=>{
    if(!b.asset) return;
    const id=bank.resolve(b,i,j);
    return (id && bank.get(id)) || bank.get(b.asset);
  };
  const add=(i:number,j:number,distant=false,compact=false)=>{

    const id=i+","+j;
    if(live.has(id)) return;
    const early=distant && compact?cached.get(id):undefined;
    const draws=early??Array.from(batches(atlas,i,j,solid,distant,compact,bank.resolve));
    cached.delete(id);
    if(preparing?.id===id)preparing=undefined;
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
  let lastX=Infinity,lastY=Infinity,lastTier=-1;
  const shade=new T.Color();
  const hand=new T.Object3D();
  let shapeRevision=-1;
  function update(s:State,c:Config,replay=false,quality=2) {
    const x=sector(s.p.x),y=sector(s.p.y);
    bank.focus(x,y,Array.isArray(c.regions)?c.regions:[],replay);
    ground.position.set(x*span,-.008,-y*span);
    terrain?.update(x,y);
    // A replay seek needs immediate coverage of the new 3 x 3 neighbourhood.
    // Defer the surrounding ring on first load and on large jumps alike.
    const moved=x!==lastX || y!==lastY;
    // Distance to the tile edge, not its centre. Both sides of a seam must
    // already be detailed on approach. Hysteresis prevents hover churn.
    const distance=(i:number,j:number)=>Math.max(Math.abs(i*span-s.p.x),Math.abs(j*span-s.p.y))-span/2;
    const reach=quality===0?13:quality===1?29:quality===2?62:96;
    // Start refining towards the direction of travel before reaching the
    // next seam. The current footprint is always included, even in reverse.
    const aheadX=Math.max(-22,Math.min(22,s.v.x*1.8));
    const aheadY=Math.max(-22,Math.min(22,s.v.y*1.8));
    const approach=(i:number,j:number)=>Math.min(distance(i,j),
      Math.max(Math.abs(i*span-s.p.x-aheadX),Math.abs(j*span-s.p.y-aheadY))-span/2);
    // Do not rebuild an entire row of sectors in the same frame. A seek,
    // a graphics change or a close approach always gets immediate coverage.
    const stagger=quality===lastTier && !replay && Math.abs(x-lastX)<=1 && Math.abs(y-lastY)<=1;
    lastTier=quality;
    const changes=[];
    for(const [id,row] of live) {
      if(moved && Math.max(Math.abs(row.i-x),Math.abs(row.j-y))>2) {drop(id);continue;}
      const d=approach(row.i,row.j);
      const far=d>reach+(row.distant?0:15);
      const small=far && (quality<2 || d>(row.compact?115:134));
      if(!row.pending && row.distant===far && row.compact===small)continue;
      changes.push({row,d,far,small});
    }
    // Leave the previous mesh on screen until its replacement is ready.
    // Re-score unfinished work every frame so a reversal cannot commit a
    // stale downgrade. A teleport has no useful previous frame to preserve.
    const deadline=performance.now()+1.6;
    let swaps=0;
    for(const {row,d,far,small} of changes.sort((a,b)=>a.d-b.d)){
      row.distant=far;row.compact=small;row.pending=false;
      for(const batch of row.draws) {
        const {mesh,blocks,shared}=batch;
        mesh.castShadow=mesh.receiveShadow=!far;
        const level=detailKey(blocks[0],far,small);
        if(shared || batch.level===level)continue;
        if(stagger && d>6 && swaps && (swaps>=6 || performance.now()>=deadline)){
          row.pending=true;
          break;
        }
        const old=mesh.geometry;
        mesh.geometry=geometry(atlas,blocks[0],row.j,far,small);
        mesh.geometry.setAttribute("surfaceKind",old.getAttribute("surfaceKind"));
        old.dispose();
        mesh.computeBoundingSphere();mesh.boundingSphere!.radius+=5;
        batch.level=level;
        swaps++;
      }
    }
    lastX=x;lastY=y;
    if(shapeRevision!==bank.revision()){
      // A group of disk reads can complete in the same frame. Update the
      // near field first. Keep old surfaces alive until their last mesh has
      // actually been detached, even if the pilot reverses direction.
      let pending=false,replaced=0;
      const rows=[...live].sort(([,a],[,b])=>approach(a.i,a.j)-approach(b.i,b.j));
      for(const [id,row] of rows){
        if(!row.draws.some(batch=>batch.blocks.some(b=>b.asset &&
            shapeFor(b,row.i,row.j)?.geometry!==(batch.shared?batch.mesh.geometry:undefined))))continue;
        if(stagger && replaced && approach(row.i,row.j)>reach){
          pending=true;
          break;
        }
        drop(id);add(row.i,row.j,row.distant,row.compact);
        replaced++;
      }
      if(!pending){
        shapeRevision=bank.revision();
        bank.sweep();
      }
      swaps+=replaced;
    }
    // Fill the near field immediately. Prewarm the far ring in velocity
    // order at one sector per frame. A seek cannot leave an empty floor.
    let best=-Infinity,tx=x,ty=y;
    for(let i=x-2;i<=x+2;i++) for(let j=y-2;j<=y+2;j++){
      if(live.has(i+","+j)) continue;
      if(Math.max(Math.abs(i-x),Math.abs(j-y))<=1) {
        const d=approach(i,j),far=d>reach;
        add(i,j,far,far && (quality<2 || d>115));continue;
      }
      const dx=i*span-s.p.x,dy=j*span-s.p.y;
      const score=(dx*s.v.x+dy*s.v.y)*2-Math.hypot(dx,dy);
      if(score>best){best=score;tx=i;ty=j;}
    }
    if(best>-Infinity) {
      const d=approach(tx,ty),far=d>reach;
      add(tx,ty,far,far && (quality<2 || d>115));
    }
    const art=passage(atlas.design,s.p.y);
    const earth=atlas.design.earth;
    const ray=solar(s.day,uniforms.sunRay.value,earth,earth && yearPhase(earth,c.art?.season,s.armed?s.flight:0),!!art.landform);
    const south=c.art?.water??atlas.design.water;
    const north=c.art?.water??atlas.design.next?.water??south;
    const next=masks.update({x,y,ray:{x:ray.x,y:ray.y,z:ray.z},south,north},s,replay);
    if(next && !swaps && best===-Infinity)warm(x,y,next);
    school.animate(s,c);
    grass.origin.set(Math.floor(s.p.x/.32),Math.floor(-s.p.y/.32));
    grass.rotor.set(s.p.x,s.p.z,-s.p.y);
    if(moved && terrain)grass.anchor(terrain.live,x,y,!!art.coast);
    grass.mesh.visible=art.cover>.04 && s.p.z<38 && (!terrain || (!!art.wilderness && !art.dry && !art.crops));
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
    uniforms.canopyCover.value=canopyPotential(art.earth,art.cover);
    const leafy=!!foliage && /^#[a-f0-9]{6}$/i.test(foliage);
    const woody=!!timber && /^#[a-f0-9]{6}$/i.test(timber);
    if(leafy && foliage) uniforms.foliage.value.set(foliage);
    if(woody) uniforms.timber.value.set(timber);
    uniforms.transfer.value.set(leafy?1:0,woody?1:0);
    uniforms.seconds.value=s.t;
    uniforms.channels.value.set(south,north);
    uniforms.glow.value=c.art?.glow?1:0;
    uniforms.night.value=1-s.light;
    const clarity=c.weather==="clear"?1:c.weather==="cloud"?.42:.04;
    uniforms.sunPower.value=clarity*s.light*Math.max(0,Math.min(1,8*ray.y));
    uniforms.snow.value=Math.max(art.snowpack??0,frost,s.snow??Number(c.weather==="snow"));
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
    actors:atlas.design.herd?pasture(atlas):atlas.design.cloudSea || atlas.design.wilderness?[]:atlas.design.promenade?
      [-1,1].map((sign,i)=>{
        const phase=seedFor(atlas.seed,i,58)%100/100;
        const x=sign*(1.28+.46*phase),start=6+4*phase,end=15+3*phase;
        return {kind:i?2:0,from:point(x,i?end:start),to:point(x,i?start:end),
          speed:.8+.46*phase,size:1.8,radius:.37};
      }):[-1,1].map((sign,i)=>({kind:i?2:0,from:point(1.6*sign,4),to:point(1.6*sign,14),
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
    const candidates=[...byMesh.keys(),ground,...(terrain?.live.values()??[]),...actors.filter(a=>a.visible)];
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
    masks.stop();preparing=undefined;cached.clear();deferred.clear();
    terrain?.dispose();bank.dispose();grass.dispose();imprint.dispose();solid.dispose();simple.dispose();
    for(const item of Object.values(cloth??{}))item.value.dispose();
  }
  return {world,view:{scene,obstacles,stream:{bank,update,preview,framed,dispose,count:()=>live.size}}};
}
