// Synthetic, Earth-like regions. Latitude is signed, season runs from local
// spring (0) through winter (3). Moisture is a relative climate prior, not
// today's weather. Only these three numbers travel in the saved world.
export type Earth=[latitude:number,season:number,moisture:number];
const rad=Math.PI/180;
const bound=(x:number)=>Math.max(0,Math.min(1,x));
export function geography(text:string) {
  const pole=/北极|南极|极地|南极洲|\b(?:arctic|antarctic|antarctica|polar)\b/i;
  const tropics=/热带|雨林|\b(?:tropic(?:al)?|rainforest)\b/i;
  const southern=/南半球|南极|\b(?:southern hemisphere|antarctic|antarctica)\b/i.test(text);
  const lat=/(北纬|南纬)\s*(\d{1,2}(?:\.\d+)?)\s*[°度]?|(\d{1,2}(?:\.\d+)?)\s*°\s*([NS])\b/i;
  const at=text.match(lat);
  const degrees=at?Number(at[2]??at[3]):NaN;
  const latitude=degrees<=90 ? degrees*(at?.[1]==="南纬" || at?.[4]?.toUpperCase()==="S"?-1:1):
    /赤道|\bequator(?:ial)?\b/i.test(text)?0:(southern?-1:1)*(pole.test(text)?76:tropics.test(text)?11:42);
  const season=/冬季|冬天|冬日|严冬|隆冬|\bwinter\b/i.test(text)?3:
    /夏季|夏天|夏日|盛夏|\bsummer\b/i.test(text)?1:
    /秋天|秋季|秋日|深秋|\b(?:fall|autumn)\b/i.test(text)?2:0;
  const moisture=/沙漠|荒漠|沙丘|戈壁|干旱|干燥|\b(?:dry|arid|desert|dunes?)\b/i.test(text)?.09:
    /湿润|潮湿|湿地|雨林|多雨|\b(?:humid|rainforest|wetlands?)\b/i.test(text)?.93:.56;
  // Keep qualifiers out of the list of objects to synthesize.
  const subject=text.replace(lat," ").replace(/北半球|南半球|赤道|热带|极地|南极洲?|北极|湿润|潮湿|多雨|干旱|干燥|春季|夏季|秋季|冬季|冬日|严冬|隆冬|盛夏|深秋|\b(?:(?:southern|northern) hemisphere|equator(?:ial)?|tropical|antarctic(?:a)?|arctic|polar|dry|arid|humid|spring|winter|autumn|summer)\b/gi," ").trim();
  const polar=!!(pole.test(text) || degrees>=70);
  const landscape=polar && /^(?:[的\s]|春天|冬天|冬季|夏天|秋天|in|at|the|a)*$/i.test(subject)?
    (/[\u3400-\u9fff]/.test(text)?"冰川山谷":"glacial valley"):subject||text;
  return {earth:[latitude,season,moisture] as Earth,subject:landscape};
}

export function phase(earth:Earth,cycle?:number,seconds=0){
  return cycle===undefined?earth[1]:(cycle+seconds/180)%4;
}

// Local apparent solar time. No host date, time zone or wall clock.
// One coarse seasonal declination, in the observer's local hemisphere.
function declination(latitude:number,season:number){
  return 23.44*rad*Math.sin(season*Math.PI/2)*(latitude<0?-1:1);
}
export function sunlight(earth:Earth,hour:number,season=earth[1]){
  const lat=earth[0]*rad,dec=declination(earth[0],season);
  const angle=(hour-12)*Math.PI/12;
  const meridian=Math.cos(dec)*Math.cos(angle);
  const east=-Math.cos(dec)*Math.sin(angle);
  const north=Math.cos(lat)*Math.sin(dec)-Math.sin(lat)*meridian;
  const up=Math.sin(lat)*Math.sin(dec)+Math.cos(lat)*meridian;
  return {east,north,up,light:.02+.98*bound((up+.105)/.68)};
}

export function twilight(earth:Earth|undefined,hour:number,season=earth?.[1]){
  if(!earth || season===undefined)return hour;
  const cosine=-Math.tan(earth[0]*rad)*Math.tan(declination(earth[0],season));
  // Polar day/night has no sunrise or sunset. Do not synthesize one.
  if(Math.abs(cosine)>=1)return hour;
  const delta=Math.acos(cosine)*12/Math.PI-6;
  return Math.max(0,Math.min(23.99,hour+(hour<12?-delta:delta)));
}

// Integrate direct exposure over the day rather than using the current
// camera hour. Terrain, vegetation and clearance must survive a time change.
export function exposure(earth:Earth){
  const rays=Array.from({length:12},(_,i)=>sunlight(earth,2*i+1)).filter(r=>r.up>0);
  return (east:number,north:number,up:number)=>{
    let energy=0;
    for(const ray of rays)energy+=Math.max(0,east*ray.east+north*ray.north+up*ray.up);
    return bound(energy/4);
  };
}

// Relative indices, not a forecast. Prevailing winds use the same ENU
// direction as the flight integrator. Ridges shelter the downwind slope.
export const breeze={east:.31,north:.16};
// Potential for a closed, multi-storey canopy. Temperature and long-term
// moisture both matter. One rain shower cannot turn a dry plain into a forest.
export function canopyPotential(earth:Earth|undefined,cover:number){
  return earth?bound((48-Math.abs(earth[0]))/25)*bound((earth[2]-.48)/.44)*bound((cover-.45)/.45):0;
}
export function habitat(earth:Earth,light:number,rise:number,windward:number,hollow:number,riverDistance:number){
  const latitude=Math.abs(earth[0]);
  const summer=Math.sin(earth[1]*Math.PI/2);
  const stream=1-bound((riverDistance-3)/17);
  const cold=bound((latitude-48)/27)+.22*rise;
  const wet=bound(earth[2]+.23*windward+.16*hollow+.27*stream-.23*light);
  const growing=bound(1.18-1.26*cold+.22*light);
  const trees=growing*bound(.17+wet*1.46);
  const retention=.35*(.5-light)-.13*windward+.14*hollow+.18*cold-.08*summer;
  return {trees,wet,retention};
}
