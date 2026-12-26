(function(root){
'use strict';
function withLimit(task,ms){
  let timer;
  const limit=new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('面捕超时')),ms)});
  return Promise.race([task,limit]).finally(()=>clearTimeout(timer));
}
class Detector{
  constructor(){this.worker=null;this.readyTask=null}
  request(packet,transfer=[]){
    const worker=this.worker;
    return new Promise((resolve,reject)=>{
      worker.onerror=e=>reject(Error(e.message));
      worker.onmessage=e=>{
        if(e.data.error)reject(Error(e.data.error));
        else resolve(e.data.result);
      };
      worker.postMessage(packet,transfer);
    });
  }
  ready(){
    if(!this.worker){
      this.worker=new Worker('/assets/landmarks.js');
      this.readyTask=withLimit(this.request({init:true}),30000);
    }
    return this.readyTask;
  }
  async read(video){
    if(!this.worker||!video.videoWidth||video.readyState<3)return null;
    const worker=this.worker,stamp=performance.now();
    const bitmap=await createImageBitmap(video);
    if(worker!==this.worker){bitmap.close();return null}
    return withLimit(this.request({bitmap,stamp},[bitmap]),8000);
  }
  close(){
    this.worker?.terminate();
    this.worker=null;this.readyTask=null;
  }
}
root.Tracking={Detector,withLimit};
})(globalThis);
