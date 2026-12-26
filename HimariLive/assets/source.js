(async function(){
'use strict';
const corner=new URLSearchParams(location.search).get('corner')==='1';
if(corner)document.getElementById('layer').className='corner';
const rig=await mountAvatars(corner?720:990);
const feed=new EventSource('/events');
const still=Motion.rest(), current=Motion.rest();
let desk='idle',heldDesk='idle';
let target=still,zoom=1.07,last=-10000,frame=-10000,skin='chibi',since=performance.now(),frames=0;
feed.onmessage=e=>{
  const packet=JSON.parse(e.data);
  desk=packet.desk==='demo'?packet.demoStart:packet.desk;
  // 帧暂时中断时结束点击和敲键，右手仍停在上次使用的设备上。
  heldDesk=Array.isArray(desk)?[desk[0],desk[1],desk[2],0,0,desk[5]]:'idle';
  target=packet.pose;zoom=packet.zoom;skin=packet.skin;last=performance.now();
};
function draw(now){
  requestAnimationFrame(draw);
  const ms=now-frame;
  if(ms<(rig.gpu?1000/60-1:1000/26-1))return;
  frame=now;
  const active=now-last<760;
  const next=active?target:still;
  for(const k of Motion.keys){
    const speed=!active?8:['mouth','l','r'].includes(k)?78:41;
    current[k]=Motion.mix(current[k],next[k],1-Math.exp(-ms*speed*.001));
  }
  rig.render(current,now*.001,zoom,skin,active?desk:heldDesk);
  frames++;
  if(now-since>=2000){
    const label=skin==='chibi'?'3D 小日鞠 · 键鼠桌面':'大日鞠';
    document.title='日鞠 · 透明输出 | '+label+' · '+Math.round(frames*1000/(now-since))+' FPS';
    since=now;frames=0;
  }
}
requestAnimationFrame(draw);
addEventListener('pagehide',()=>feed.close());
})();
