'use strict';
importScripts('/assets/motion.js');
let engine;
const crop=new OffscreenCanvas(24,16);
const ctx=crop.getContext('2d',{willReadFrequently:true});
// 只统计眼睛附近过亮像素的占比。画面在同一帧内释放。
function reflection(bitmap,points,a,b){
  const w=bitmap.width,h=bitmap.height,span=Math.abs(points[a].x-points[b].x)*w;
  const x=.5*(points[a].x+points[b].x)*w,y=.5*(points[a].y+points[b].y)*h;
  ctx.clearRect(0,0,24,16);
  ctx.drawImage(bitmap,x-.52*span,y-.32*span,1.04*span,.64*span,0,0,24,16);
  const pixels=ctx.getImageData(0,0,24,16).data;
  ctx.clearRect(0,0,24,16);
  let white=0;
  for(let i=0;i<pixels.length;i+=4){
    if(Math.min(pixels[i],pixels[i+1],pixels[i+2])>230)white++;
  }
  return white/384;
}
async function init(){
  const {FaceLandmarker,FilesetResolver}=await import('/assets/vision_bundle.mjs');
  const wasm=await FilesetResolver.forVisionTasks(location.origin+'/assets');
  engine=await FaceLandmarker.createFromOptions(wasm,{
    baseOptions:{modelAssetPath:location.origin+'/models/face_landmarker.task',delegate:'CPU'},
    runningMode:'VIDEO',numFaces:1,outputFaceBlendshapes:true,
    minFaceDetectionConfidence:.55,minFacePresenceConfidence:.55,minTrackingConfidence:.55
  });
}
function detect(bitmap,stamp){
  const frame=engine.detectForVideo(bitmap,stamp);
  if(!frame.faceLandmarks.length)return;
  const points=frame.faceLandmarks[0],scores=frame.faceBlendshapes[0].categories;
  const values=Object.fromEntries(scores.map(c=>[c.categoryName,c.score]));
  if(points.length!==478||scores.length!==52)throw Error('面捕模型输出不完整');
  const mesh=points.map(p=>[p.x*bitmap.width,p.y*bitmap.height]);
  const m=Motion.measure(mesh,bitmap.width,bitmap.height);
  if(!m)return;
  return {...m,blinkL:values.eyeBlinkLeft,blinkR:values.eyeBlinkRight,
    glareL:reflection(bitmap,points,362,263),glareR:reflection(bitmap,points,33,133),
    jaw:values.jawOpen,grin:(values.mouthSmileLeft+values.mouthSmileRight)*.5,
    pucker:Math.max(values.mouthPucker,values.mouthFunnel),browUp:values.browInnerUp};
}
self.onmessage=async({data})=>{
  try{
    if(data.init){await init();postMessage({result:true});return}
    postMessage({result:detect(data.bitmap,data.stamp)});
  }catch(error){
    postMessage({error:error.message});
  }finally{data.bitmap?.close()}
};
