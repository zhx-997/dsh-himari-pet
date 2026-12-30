(function(){
'use strict';
const $=id=>document.getElementById(id), now=()=>performance.now()*.001;
const driver=new Motion.Driver(), detector=new Tracking.Detector();
const posture=new Motion.Posture();
let broadcasting=false;
const video=$('camera'),select=$('device'),toggle=$('overlay'),compact=document.createElement('canvas');
const native=new URLSearchParams(location.search).has('app');
document.body.classList.toggle('native',native);
$('url').value=location.origin+'/obs';
const windowSize=$('windowSize');
let overlaySession='',returnToCorner=false;
const savedSize=localStorage.getItem('himari.windowSize');
if([...windowSize.options].some(option=>option.value===savedSize))windowSize.value=savedSize;
const defaultHint='开启时请平视镜头，睁眼、闭嘴，保持约一秒。';
let rig,mode='idle',stream=null,session=0,testStart=0,pending=false,lastVideo=-1;
let previous=-1,lastDraw=-1,lastDesktop=-1,lastPose=-1,posting=false,desktopBusy=false;
let lastUI=-1,rate=0,rateAt=0,nframes=0,serviceSeen=now(),serviceUp=true,worker;
let opts={},value=Motion.rest();
const skinButtons=document.querySelectorAll('[data-skin]');
let skin=localStorage.getItem('himari.skin')==='portrait'?'portrait':'chibi';
let inferenceMs=0,inferenceSum=0;
const deskInput=$('deskInput'),glasses=$('glasses');
let desk='idle',deskAvailable=false;
function deskMode(){
  if(skin!=='chibi')return 'idle';
  if(deskAvailable&&deskInput.checked)return 'follow';
  return mode==='test'?'demo':'idle';
}
deskInput.onchange=()=>{
  desk='idle';lastPose=-1;clockRate();updateTitle();
  if(mode!=='live')note(deskInput.checked?'正在跟随鼠标和输入节奏，不读取键名或文字。':mode==='test'?'正在演示键鼠动作。':defaultHint);
};
glasses.onchange=()=>driver.clearExpression();
function showSkin(){
  deskInput.disabled=!deskAvailable||skin!=='chibi';
  for(const button of skinButtons){
    button.disabled=!rig;
    button.setAttribute('aria-pressed',String(skin===button.dataset.skin));
  }
  updateTitle();
}
function updateTitle(){
  const label=skin==='chibi'?'3D 小日鞠 · '+(deskMode()==='follow'?'键鼠联动':'双手打字'):'大日鞠';
  const timing=mode==='live'?' · '+$('fps').textContent:'';
  const title='日鞠 · 面捕工作台 | '+label+' · '+$('trackText').textContent+timing;
  if(document.title!==title)document.title=title;
}
for(const button of skinButtons)button.onclick=()=>{
  if(!rig||skin===button.dataset.skin)return;
  skin=button.dataset.skin;
  desk='idle';rig.render(value,now(),opts.zoom,skin,desk);
  showSkin();
  clockRate();
  lastPose=lastDesktop=-1;
  localStorage.setItem('himari.skin',skin);
};
const ranges=['gain','lip','smooth','zoom'];
compact.width=compact.height=384;
const g=compact.getContext('2d',{willReadFrequently:true});
function note(text,warning=false){
  $('message').textContent=text;$('message').style.color=warning?'#ffbeac':'';
}
function badge(text,state='idle'){
  $('trackText').textContent=text;$('track').dataset.state=state;
  updateTitle();
}
function setupRanges(reset=false){
  for(const k of ranges){
    const input=$(k);
    if(reset)input.value=input.defaultValue;
    else {
      const stored=localStorage.getItem('himari.'+k);
      if(stored!==null)input.value=stored;
    }
    input.oninput=()=>{
      opts[k]=Number(input.value)/100;
      input.nextElementSibling.textContent=input.value+'%';
      input.style.setProperty('--v',100*(input.value-input.min)/(input.max-input.min)+'%');
      localStorage.setItem('himari.'+k,input.value);
    };
    input.oninput();
  }
}
function clockRate(){
  if(worker)worker.postMessage(document.hidden?(mode==='idle'&&!toggle.checked&&!broadcasting&&deskMode()!=='follow'?250:32):0);
}
function controls(){
  const busy=mode==='loading'||mode==='live';
  toggle.disabled=!rig;
  $('corner').disabled=!toggle.checked;
  $('start').disabled=!rig;
  $('startLabel').textContent=busy?'关闭面捕':'开启面捕';
  $('start').classList.toggle('on',busy);
  $('test').disabled=busy||!rig;
  $('testLabel').textContent=mode==='test'?'停止测试':'动作测试';
  $('center').disabled=mode!=='live';
  select.disabled=busy;
  clockRate();
}
async function devices(){
  try{
    const list=(await navigator.mediaDevices.enumerateDevices()).filter(x=>x.kind==='videoinput'&&x.deviceId);
    const id=stream?.getVideoTracks?.()[0]?.getSettings?.().deviceId || select.value;
    select.replaceChildren(new Option('默认摄像头',''));
    list.forEach((item,i)=>select.add(new Option(item.label||('摄像头 '+(i+1)),item.deviceId)));
    if(list.some(d=>d.deviceId===id))select.value=id;
  }catch{/* Device names can be hidden until permission is granted. */}
}
function stop(reason='',warning=false){
  session++;
  if(toggle.checked)setOverlay(false);
  deskInput.checked=false;desk='idle';
  if(stream)for(const t of stream.getTracks()){t.onended=null;t.stop()}
  stream=null;video.pause();video.srcObject=null;
  detector.close();pending=false;
  driver.reset();value=Motion.rest();mode='idle';
  $('backend').textContent='本地模式';$('fps').textContent='— FPS';
  badge('摄像头已关闭');note(reason||defaultHint,warning);controls();
  if(rig){rig.render(value,now(),opts.zoom,skin,desk);send(value,true)}
}
function fail(e){
  console.error(e);
  const why={
    NotAllowedError:'未获得摄像头权限。请检查 Windows 相机隐私设置并允许本次访问。',
    NotFoundError:'没有找到摄像头，请检查连接。',
    OverconstrainedError:'所选摄像头不可用，请切回默认摄像头。',
    NotReadableError:'摄像头可能被占用。请关闭其他视频程序或 OBS 的摄像头源。',
    AbortError:'摄像头连接已中断，请重新开启。',
  };
  stop(why[e.name]||'面捕初始化失败。请检查摄像头和本地模型文件。',true);
}
async function start(){
  if(mode==='live'||mode==='loading'){stop();return}
  if(!navigator.mediaDevices?.getUserMedia){
    note('当前窗口无法使用摄像头，请检查相机权限。',true);return;
  }
  const id=++session;
  mode='loading';driver.reset();controls();
  badge('等待摄像头','busy');note('请允许本次摄像头访问。');
  try{
    const settings={width:{ideal:1280},height:{ideal:720},frameRate:{ideal:30,max:30}};
    if(select.value)settings.deviceId={exact:select.value};
    else settings.facingMode='user';
    const s=await navigator.mediaDevices.getUserMedia({video:settings,audio:false});
    if(id!==session){s.getTracks().forEach(t=>t.stop());return}
    stream=s;video.srcObject=s;
    if(native&&!toggle.checked)setOverlay(true);
    s.getVideoTracks()[0].onended=()=>{if(session===id)stop('摄像头已断开，请重新连接。',true)};
    badge('准备面捕模型','busy');note('正在本机加载模型，首次开启可能需要几秒。');
    devices();
    await Promise.all([Tracking.withLimit(video.play(),14000),detector.ready()]);
    if(id!==session)return;
    lastVideo=-1;rate=0;nframes=0;inferenceSum=0;rateAt=now();mode='live';controls();calibrate();
  }catch(e){if(id===session)fail(e)}
}
function calibrate(){
  if(mode!=='live')return;
  driver.reset();badge('等待正脸','busy');note('请睁眼、自然闭嘴，平视摄像头。');
}
async function capture(){
  if(pending||mode!=='live'||video.readyState<3||video.currentTime===lastVideo)return;
  pending=true;lastVideo=video.currentTime;
  const id=session;
  try{
    const began=now(),measure=await detector.read(video);
    if(id!==session||measure===null)return;
    const time=now();
    const seconds=time-began;
    inferenceSum+=seconds;nframes++;
    if(time-rateAt>=.9){
      rate=Math.round(nframes/(time-rateAt));inferenceMs=Math.round(1000*inferenceSum/nframes);
      nframes=0;inferenceSum=0;rateAt=time;
    }
    // 恢复最小化窗口时，舍弃后台积压的旧表情。
    if(seconds<.5)driver.push(measure,time,glasses.checked);
    if(document.hidden)advance(time,true);
  }catch(e){if(session===id)fail(e)}
  finally{if(id===session)pending=false}
}
function display(t){
  if(t-lastUI<.08)return;
  lastUI=t;
  for(const [key,name] of [['l','leftEye'],['r','rightEye'],['mouth','talk'],['smile','happy']]){
    $(name).style.transform='scaleX('+Motion.clip(value[key])+')';
  }
  if(mode==='live'){
    $('backend').textContent='MediaPipe · 本地';
    $('fps').textContent=rate?rate+' FPS · 识别 '+inferenceMs+' ms':'— FPS';
    const lost=t-driver.last>driver.hold;
    if(!driver.neutral){
      badge(lost?'等待正脸':'校准中 '+driver.samples.length+' / 9','busy');
      note('平视摄像头，睁眼、自然闭嘴，保持正脸。');
    }else if(lost){
      badge('跟踪中断','busy');note('请回到镜头正前方，角色会自动恢复跟随。',true);
    }else{
      badge('面捕已连接','ok');
      note(driver.eyeState||'面捕中。换坐姿后，可重新校准正脸。',!!driver.eyeState);
    }
  }
}
async function send(pose,force=false){
  if(posting&&!force)return;
  posting=true;
  try{
    const request=deskMode();
    const demoStart=request==='demo'?performance.timeOrigin*.001+testStart:0;
    const r=await fetch('/pose',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({pose,zoom:opts.zoom,skin,desk:request,demoStart}),keepalive:force});
    if(!r.ok)throw Error('pose '+r.status);
    const action=await r.json();
    if(request===deskMode())desk=action==='demo'?demoStart:action;
    serviceSeen=now();
  }catch(error){
    if(serviceUp){console.error(error);note('动作发送失败，请检查本机服务。',true)}
  }
  finally{posting=false}
}
function setOverlay(enabled){
  toggle.checked=enabled;
  if(enabled)overlaySession=crypto.randomUUID();
  $('corner').disabled=!enabled;
  clockRate();
  desktop(enabled);
}
windowSize.onchange=()=>{
  localStorage.setItem('himari.windowSize',windowSize.value);
  lastDesktop=-1;
};
$('corner').onclick=()=>{returnToCorner=true;lastDesktop=-1};
function applyWindowCommand(command){
  if(command==='close')stop();
  else if(command==='portrait'||command==='chibi'){
    document.querySelector('[data-skin="'+command+'"]').click();
  }else if(typeof command==='number'){
    windowSize.value=String(command);windowSize.onchange();
  }
}
if(native)window.himariDesktop={stop:()=>stop()};
async function desktop(enabled){
  if(desktopBusy)return;
  desktopBusy=true;
  const id=overlaySession;
  let data=new Uint8Array(0);
  try{
    if(enabled){
      const side=384*Number(windowSize.value)/100;
      if(compact.width!==side)compact.width=compact.height=side;
      g.clearRect(0,0,side,side);
      g.drawImage(rig.canvas,0,0,side,side);
      const px=g.getImageData(0,0,side,side).data;
      // UpdateLayeredWindow needs premultiplied BGRA.
      for(let i=0;i<px.length;i+=4){
        const alpha=px[i+3]/255,red=px[i];
        px[i]=px[i+2]*alpha;px[i+1]*=alpha;px[i+2]=red*alpha;
      }
      data=px;
    }
    const headers={'Content-Type':'application/octet-stream','X-Himari-Skin':skin,
      'X-Himari-Scene':'desk','X-Himari-Session':id,'X-Himari-Corner':returnToCorner?'1':'0'};
    returnToCorner=false;
    const res=await fetch('/overlay',{method:'POST',headers,body:data,keepalive:!enabled});
    if(!res.ok)throw Error('overlay');
    if(res.status===200){
      const command=await res.json();
      if(id===overlaySession&&toggle.checked)applyWindowCommand(command);
    }
  }catch(error){
    toggle.checked=false;stop('悬浮窗连接失败，已停止面捕。请检查本机服务。',true);console.error(error);
  }finally{
    desktopBusy=false;
    if(enabled&&!toggle.checked)desktop(false);
  }
}
function advance(t,fromCapture=false){
  if(!rig)return;
  if(!fromCapture&&mode==='live')capture();
  const dt=Math.min(.25,Math.max(0,t-previous));previous=t;
  value=mode==='live'?driver.read(t,dt,opts):mode==='test'?Motion.rehearsal(t-testStart):Motion.rest();
  posture.apply(value,t,dt,mode,deskMode()==='follow'?desk:null);
  const needsCanvas=(!document.hidden||toggle.checked);
  const resting=mode==='idle'&&deskMode()!=='follow';
  const drawPeriod=resting ? .080 : document.hidden ? .049 : rig.gpu ? .015 : .039;
  if(needsCanvas&&t-lastDraw>=drawPeriod){
    rig.render(value,t,opts.zoom,skin,desk);lastDraw=t;
  }
  if(t-lastPose>=(mode==='idle'&&!broadcasting&&deskMode()!=='follow' ? .21 : .031)){
    lastPose=t;send(value);
  }
  if(toggle.checked&&t-lastDesktop>=.049&&lastDraw>lastDesktop){
    lastDesktop=t;desktop(true);
  }
  if(!document.hidden)display(t);
}
function animation(){
  requestAnimationFrame(animation);
  if(!document.hidden)advance(now());
}
async function status(){
  try{
    const res=await fetch('/status',{cache:'no-store'}),s=await res.json();
    if(s.app!=='himari-live-v1'||!s.skins?.includes(skin)||typeof s.desk!=='boolean')throw Error('unavailable');
    deskAvailable=s.desk;deskInput.disabled=!deskAvailable||skin!=='chibi';
    serviceUp=true;serviceSeen=now();
    if(broadcasting!==(s.sources>0)){broadcasting=s.sources>0;clockRate()}
    $('server').textContent=s.overlayError?'悬浮窗不可用，OBS 输出仍可用':'本机服务已连接';
    $('obsState').textContent=s.sources?'已连接 '+s.sources+' 个画面':'等待连接';
    $('obsState').style.color=s.sources?'var(--green)':'';
    $('desktopRow').hidden=!s.desktop;
    if(!s.desktop&&toggle.checked)stop('悬浮窗不可用，已停止面捕。',true);
  }catch{
    $('server').textContent='连接中断，请重新启动本机服务';
    $('obsState').textContent='连接中断';
    if(serviceUp&&now()-serviceSeen>3){serviceUp=false;stop('本机服务断开，摄像头已关闭。请重新启动。',true)}
  }
}
$('copy').onclick=async()=>{
  const el=$('url');
  try{await navigator.clipboard.writeText(el.value);$('copyText').textContent='已复制'}
  catch{el.select();$('copyText').textContent=document.execCommand('copy')?'已复制':'请手动复制'}
  setTimeout(()=>{$('copyText').textContent='复制'},1800);
};
$('reset').onclick=()=>setupRanges(true);
$('center').onclick=calibrate;
$('start').onclick=start;
$('test').onclick=()=>{
  if(mode==='test'){stop();return}
  if(mode!=='idle')return;
  testStart=now();mode='test';controls();badge('动作测试 · 摄像头关闭','demo');
  if(native&&!toggle.checked)setOverlay(true);
  note(deskMode()==='demo'?'演示双手打字、右手移到鼠标再回位。勾选「键鼠联动」即可跟随操作。':'正在循环演示表情，摄像头保持关闭。');
};
toggle.onchange=()=>setOverlay(toggle.checked);
document.addEventListener('visibilitychange',clockRate);
addEventListener('pagehide',()=>{stop();worker?.postMessage(0)});
addEventListener('pageshow',e=>{if(e.persisted)clockRate()});
navigator.mediaDevices?.addEventListener?.('devicechange',devices);
showSkin();setupRanges();devices();setInterval(status,1650);
Promise.all([mountAvatars(810),status()]).then(([r])=>{
  rig=r;
  showSkin();note(defaultHint);rig.render(value,now(),opts.zoom,skin);
  worker=new Worker('/assets/clock.js');worker.onmessage=()=>{if(document.hidden)advance(now())};
  controls();requestAnimationFrame(animation);
  if(new URLSearchParams(location.search).get('preview')==='1'){
    $('test').click();
    if(!$('desktopRow').hidden&&!toggle.checked)toggle.click();
    history.replaceState(null,'','/');
  }
}).catch(e=>{console.error(e);note('角色加载失败。请检查模型文件与浏览器 WebGL 2 支持。',true)});
})();
