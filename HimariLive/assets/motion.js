/* Normalized controls in mirror view. No images enter the output protocol. */
(function (root) {
'use strict';
const clip=(x,a=0,b=1)=>Math.min(b,Math.max(a,x));
const mix=(a,b,k)=>a+(b-a)*k;
const ease=x=>{x=clip(x);return x*x*(3-2*x)};
const rest=()=>({yaw:0,pitch:0,roll:0,x:0,y:0,l:1,r:1,mouth:0,width:0,smile:0,brow:0,gx:0,gy:0,
  lean:0,focus:0,chin:0,stretch:0,nap:0,relax:0});
const keys=Object.keys(rest());
function median(xs){const s=xs.slice().sort((a,b)=>a-b);return s[Math.floor(s.length/2)]}
function dead(x,d){return Math.sign(x)*Math.max(0,Math.abs(x)-d)}
function measure(pts,w,h){
  if(!pts||pts.length!==478)return;
  const avg=(...ii)=>[0,1].map(k=>ii.reduce((s,i)=>s+pts[i][k],0)/ii.length);
  const a=avg(33,133),b=avg(362,263),dx=b[0]-a[0],dy=b[1]-a[1];
  const d=Math.hypot(dx,dy);
  if(d<Math.max(22,w*.05)||dx<0)return;
  const mid=[(a[0]+b[0])/2,(a[1]+b[1])/2];
  // Undo roll before measuring height and horizontal displacement.
  const project=p=>[((p[0]-mid[0])*dx+(p[1]-mid[1])*dy)/(d*d),
    ((p[1]-mid[1])*dx-(p[0]-mid[0])*dy)/(d*d)];
  const x=(...ii)=>project(avg(...ii))[0], y=(...ii)=>project(avg(...ii))[1];
  const er=Math.abs(y(144,145,153)-y(160,159,158))/Math.max(.16,Math.abs(x(33)-x(133)));
  const el=Math.abs(y(380,374,373)-y(385,386,387))/Math.max(.16,Math.abs(x(263)-x(362)));
  const gaze=[(x(468)+x(473))/2,(y(468)+y(473))/2];
  const m={yaw:-x(1),pitch:y(1),roll:-Math.atan2(dy,dx),x:1-mid[0]/w,y:mid[1]/h,
    eyeSpan:d/w,faceHeight:Math.hypot(pts[10][0]-pts[152][0],pts[10][1]-pts[152][1])/h,
    l:el,r:er,mouth:Math.max(0,y(14,87,317)-y(13,82,312)),
    width:Math.abs(x(291)-x(61)),smile:(y(13,14)-y(61,291))+.23*Math.abs(x(291)-x(61)),brow:-y(105,334,66,296),
    gx:-gaze[0],gy:gaze[1],spanL:Math.abs(x(362)-x(263)),spanR:Math.abs(x(33)-x(133)),
    irisL:-x(473)+.5,irisR:-x(468)-.5};
  return m.faceHeight>0&&Object.values(m).every(Number.isFinite)?m:undefined;
}
class Driver{
  constructor(){this.reset()}
  reset(){
    this.neutral=null;this.samples=[];this.last=-1e8;this.hold=.46;
    this.value=rest();this.goal=rest();this.clearExpression();
  }
  clearExpression(){
    this.lids={l:0,r:0};this.talking=false;this.parted=false;
    this.previousGaze=[0,0];this.history=[];this.eyeState='';
  }
  push(m,now,glasses=true){
    if(!m)return;
    const step=now-this.last;
    if(step>this.hold){
      this.clearExpression();
      if(!this.neutral)this.samples=[];
    }
    if(step>0&&step<3)this.hold=clip(step*2.1,.46,2.6);
    this.last=now;
    if(!this.neutral){
      if(Math.min(m.l,m.r)<.085||Math.max(m.blinkL,m.blinkR)>.62)return;
      this.samples.push(m);
      if(this.samples.length<9)return;
      const fields=Object.keys(m);
      this.neutral=Object.fromEntries(fields.map(k=>[k,median(this.samples.map(v=>v[k]))]));
      // 用校准时的中位绝对偏差估计静止噪声，不用单帧极值改写基准。
      this.noise=Object.fromEntries(fields.map(k=>[k,median(this.samples.map(v=>Math.abs(v[k]-this.neutral[k])))]));
      this.samples=[];
    }
    const n=this.neutral,u=rest();
    const delta=k=>m[k]-n[k];
    const blink={},blocked={};
    // 用眼睑开合与模型的眨眼系数交叉判断。左右眼保留各自的中性值。
    for(const k of ['l','r']){
      const side=k.toUpperCase(),name='blink'+side,shine='glare'+side;
      const model=clip(delta(name)/Math.max(.38,1-n[name]));
      const lid=clip((.88-m[k]/n[k])/.58);
      blink[k]=.58*model+.42*lid;
      const narrow=m['span'+side]/n['span'+side]<.70;
      const bright=m[shine]>.19||delta(shine)>.085;
      blocked[k]=glasses&&(bright||narrow||Math.abs(model-lid)>.66);
    }
    const both=blocked.l&&blocked.r,paired=Math.min(blink.l,blink.r)>.38;
    this.eyeState=both?'双眼信号不稳，保持视线':blocked.l||blocked.r?'单眼信号不稳，双眼联动':'';
    for(const k of ['l','r']){
      if(both){u[k]=mix(this.goal[k],1,.16);this.lids[k]=0;continue}
      const b=blink[k],limit=glasses ? 3 : 2;
      if(b<.19)this.lids[k]=0;
      else if(paired||(!glasses&&b>.73))this.lids[k]=limit;
      else if(b>.34)this.lids[k]=Math.min(limit,this.lids[k]+1);
      else if(this.lids[k]<limit)this.lids[k]=0;
      if(this.lids[k]>=limit)u[k]=1-ease((b-.19)/.55);
    }
    if(blocked.l!==blocked.r){
      const good=blocked.l?'r':'l';
      u.l=u.r=1-ease((blink[good]-.28)/.46);
    }
    const gap=.72*delta('mouth')+.28*delta('jaw')*.46;
    const on=clip(3.5*this.noise.mouth,.021,.048),off=.5*on;
    if(gap<=off)this.talking=false;
    else if(gap>=on&&(this.parted||gap>on+.033))this.talking=true;
    this.parted=gap>=on;
    u.mouth=this.talking?clip((gap-off)*5.15):0;
    // 微笑、唇宽和视线用三帧中位数去掉孤立尖峰，不延迟大幅张嘴。
    this.history.push(m);
    if(this.history.length>3)this.history.shift();
    const steady=(k,min,gain)=>{
      const value=median(this.history.map(v=>v[k]));
      return dead(value-n[k],clip(this.noise[k]*3,min,min*2))*gain;
    };
    u.yaw=clip(dead(delta('yaw'),.013)*4.15,-1,1);
    u.pitch=clip(dead(delta('pitch'),.016)*5.3,-1,1);
    u.roll=clip(dead(delta('roll'),.022)*2.25,-1,1);
    u.x=clip(dead(delta('x'),.017)*4.1,-1,1);
    u.y=clip(dead(delta('y'),.017)*3.4,-1,1);
    // 转头主要缩短眼距，点头主要缩短脸高。优先使用受姿态影响较小的尺度。
    const scale=median(this.history.map(v=>Math.max(v.eyeSpan/n.eyeSpan,v.faceHeight/n.faceHeight)));
    u.lean=clip(dead(Math.log(scale),.036)*4.8,-1,1);
    u.width=clip(steady('width',.033,4.7)-clip(steady('pucker',.07,.84)),-1,1);
    u.smile=clip(.35*steady('smile',.029,5.4)+.65*steady('grin',.055,1.55)-u.mouth*.08,-.38,1);
    u.brow=clip(.7*steady('brow',.018,10)+.3*steady('browUp',.06,1.8),-1,1);
    const eyesAgree=Math.abs(delta('irisL')-delta('irisR'))<.042;
    if(Math.min(u.l,u.r)>.65&&(!glasses||(!blocked.l&&!blocked.r&&eyesAgree))){
      this.previousGaze=[clip(steady('gx',.009,15),-1,1),clip(steady('gy',.009,15),-1,1)];
    }
    [u.gx,u.gy]=this.previousGaze;
    this.goal=u;
  }
  read(now,dt,options={}){
    const fresh=now-this.last<this.hold && !!this.neutral;
    const target=fresh?this.goal:rest(),smooth=options.smooth??.5;
    for(const k of keys){
      const eye=k==='l'||k==='r',lip=k==='mouth'||k==='width';
      const rate=k==='lean'?4.6:!fresh?8:eye?36-16*smooth:lip?29-16*smooth:17-11*smooth;
      const raw=target[k];
      const factor=(k==='mouth'?(options.lip??1):['yaw','pitch','roll','x','y'].includes(k)?(options.gain??1):1);
      this.value[k]=mix(this.value[k],clip(raw*factor,-1,1),1-Math.exp(-dt*rate));
    }
    return {...this.value};
  }
}
// 预览和 OBS 共用控制页生成的动作。只在开启键鼠联动时统计输入节奏。
class Posture{
  constructor(){
    this.lastInput=null;this.mouseSince=null;this.beat=null;this.taps=[];
    this.nextBlink=null;this.double=false;this.body=rest();
  }
  apply(p,t,dt,mode,desk){
    const follow=Array.isArray(desk);
    if(!follow){
      this.lastInput=this.mouseSince=this.beat=null;
      this.taps.length=0;
    }else{
      const hit=this.beat!==null&&desk[2]!==this.beat;
      if(hit)this.taps.push(t);
      this.beat=desk[2];
      if(this.lastInput===null||hit||desk[3]||desk[4])this.lastInput=t;
      if(desk[5])this.mouseSince??=t;
      else this.mouseSince=null;
    }
    while(this.taps.length&&this.taps[0]<t-1.15)this.taps.shift();
    const quiet=follow?t-this.lastInput:0;
    const elapsed=this.mouseSince===null?0:t-this.mouseSince;
    const pulse=(x,a,b,c,d)=>ease((x-a)/(b-a))-ease((x-c)/(d-c));
    const smooth=(key,goal,inRate,outRate,maxSpeed=Infinity)=>{
      const x=this.body[key],rate=goal>x?inRate:outRate;
      this.body[key]=dt>0?x+clip((goal-x)*(1-Math.exp(-dt*rate)),-maxSpeed*dt,maxSpeed*dt):x;
      p[key]=this.body[key];
    };
    smooth('focus',ease((this.taps.length-2)/4),3,1.9);
    smooth('relax',ease((quiet-1.7)/3.2),2.4,3);
    const support=pulse(elapsed%36,8,9.25,14.5,15.8)*(1-ease((quiet-13)/3));
    smooth('chin',support*(1-ease((Math.abs(p.yaw)-.35)/.38)),9,6,1.9);
    // 长时间没有输入时轮换舒展和打盹。面捕开启时不接管真实的头部和眼睛。
    const idle=mode==='idle';
    const restTime=quiet%72;
    smooth('stretch',idle?pulse(restTime,24,25.8,27.1,29.3):0,6,4.8);
    smooth('nap',idle?pulse(restTime,48,51.4,57.5,60):0,5,4.4);
    if(!idle){
      this.nextBlink=null;this.double=false;
      return;
    }
    if(this.nextBlink===null)this.nextBlink=t+1.4+Math.random()*2.2;
    const phase=t-this.nextBlink;
    const blink=pulse(phase,0,.082,.136,.278);
    if(phase>=.278){
      this.double=!this.double&&Math.random()<.12;
      this.nextBlink=t+(this.double ? .12 : 2.35+Math.random()*4.35);
    }
    p.l=p.r=1-Math.max(blink,ease(p.nap*2),.88*p.stretch);
    p.pitch=.15*p.focus+.39*p.nap-.24*p.stretch;
    p.roll=.34*p.chin-.29*p.nap;
    p.gy=.18*p.focus;
  }
}
// This explicit camera-free check is never used to simulate a connected face.
function rehearsal(t){
  t%=10;
  const step=(a,b)=>ease((t-a)/(b-a));
  const pulse=(a,b,c,d)=>step(a,b)-step(c,d);
  const blink= [1,4.65,8.95].reduce((p,v)=>p+pulse(v-.10,v,v+.055,v+.2),0);
  const v=rest();
  v.yaw=.79*(pulse(1,1.96,2.33,3.22)-pulse(2.65,3.65,3.9,4.91));
  v.lean=.68*pulse(.45,1.38,2.25,3.26)-.58*pulse(6.8,7.6,8.1,9.2);
  v.roll=.27*v.yaw-.36*pulse(7.48,8.3,8.78,9.76);
  v.pitch=.83*pulse(4.8,5.28,5.36,5.9)-.29*pulse(5.48,5.94,6.04,6.49);
  v.gx=.75*v.yaw+.4*pulse(7.03,7.53,7.87,8.32);
  v.gy=.76*v.pitch;
  v.mouth=[[.42,6.1],[.76,6.46],[.39,6.74],[.63,7.04],[.3,7.39],[.56,7.76],[.18,8.05]]
     .reduce((p,[a,b])=>p+a*pulse(b-.12,b,b+.054,b+.20),0);
  v.width=-.86*pulse(6.23,6.45,6.58,6.86)+.7*pulse(6.83,7.04,7.15,7.39)-.61*pulse(7.51,7.76,7.84,8.11);
  v.smile=.85*pulse(6.52,7.46,8.94,9.91);
  v.brow=.65*pulse(5.6,6.36,7.27,8.22);
  v.l=1-blink-pulse(8.08,8.19,8.36,8.58);v.r=1-blink;
  return v;
}
root.Motion={rest,keys,measure,Driver,Posture,rehearsal,clip,mix,ease};
})(globalThis);
