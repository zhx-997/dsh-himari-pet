(function(root){
'use strict';
const {Group,Mesh,MeshStandardMaterial,MeshBasicMaterial,Vector3,Quaternion,Matrix4,
  RoundedBoxGeometry,SphereGeometry,PlaneGeometry,DirectionalLight,HemisphereLight,
  CanvasTexture,SRGBColorSpace}=H3;
const {clip,ease,mix}=Motion;
const v=(x=0,y=0,z=0)=>new Vector3(x,y,z);
const surface=(color,metalness=.04)=>new MeshStandardMaterial({color,metalness,roughness:.63});
const flat=color=>new MeshBasicMaterial({color});
const accent=new H3.Color(0x65ffdf);
function put(parent,geometry,material,x,y,z){
  const mesh=new Mesh(geometry,material);
  mesh.position.set(x,y,z);
  parent.add(mesh);
  return mesh;
}
function box(group,material,x,y,z,w,h,d,r=.004){
  return put(group,new RoundedBoxGeometry(w,h,d,2,r),material,x,y,z);
}
function matTexture(){
  const c=new OffscreenCanvas(1024,352);
  const g=c.getContext('2d');
  const bg=g.createLinearGradient(0,0,1024,352);
  bg.addColorStop(0,'#34334e');bg.addColorStop(1,'#565474');
  g.fillStyle=bg;g.fillRect(0,0,1024,352);
  g.lineWidth=3;g.strokeStyle='#9691c9';g.beginPath();g.roundRect(10,10,1004,332,19);g.stroke();
  g.strokeStyle='#aaa2d9aa';g.lineWidth=2;
  for(const r of [66,86,103]){
    g.beginPath();g.arc(147,172,r,0,2*Math.PI);g.stroke();
  }
  g.beginPath();g.moveTo(274,24);g.lineTo(274,328);g.stroke();
  for(const angle of [-.74,.74]){
    g.beginPath();g.ellipse(911,177,83,29,angle,0,2*Math.PI);g.stroke();
  }
  for(const [x,y] of [[55,59],[225,80],[78,263],[911,177],[857,84],[961,266]]){
    g.fillStyle='#c9c1ff';g.beginPath();g.moveTo(x,y-13);g.lineTo(x+3,y-3);g.lineTo(x+10,y);
    g.lineTo(x+3,y+3);g.lineTo(x,y+13);g.lineTo(x-3,y+3);g.lineTo(x-10,y);g.lineTo(x-3,y-3);g.fill();
  }
  const map=new CanvasTexture(c);map.colorSpace=SRGBColorSpace;
  return new MeshBasicMaterial({map});
}
const keyTop=.4945;
function keyboard(table){
  const group=new Group();
  group.position.set(-.089,-.008,0);
  table.add(group);
  const frame=surface(0xaca3d2),shell=surface(0x302d50);
  box(group,frame,.105,.4835,.217,.321,.009,.147,.004);
  box(group,shell,.105,.489,.217,.313,.007,.14);
  const caps=new Map(),pale=surface(0xf2efff),lilac=surface(0xbab2e9),mint=surface(0x86e7d8);
  const rows=[[1,1,1,1,1,1,1,1,1,1,1,1,1.9],
    [1,1,1,1,1,1,1,1,1,1,1,1,1.8],[1.7,1,1,1,1,1,1,1,1,1,1,2.2],
    [2,1,1,1,1,1,1,1,1,1,2.9],[1.4,1.3,1.2,5.8,1.2,1,1,1]];
  const legends=['← = 0 9 8 7 6 5 4 3 2 1 ✧','] [ P O I U Y T R E W Q ⇥',
    '↵ ; L K J H G F D S A ⇪','⇧ . , M N B V C X Z ⇧','→ ↓ ← ▬ ↑ ◆ ✦ ⌘'];
  const sheet=new OffscreenCanvas(1208,510);
  const ink=sheet.getContext('2d');
  ink.translate(sheet.width,sheet.height);ink.rotate(Math.PI);
  ink.textAlign='center';ink.textBaseline='middle';ink.fillStyle='#514b73';
  ink.font='bold 41px Segoe UI, sans-serif';
  for(const [row,widths] of rows.entries()){
    let x=-.046;
    const labels=legends[row].split(' ');
    const unit=.302/widths.reduce((a,b)=>a+b,0);
    for(const [i,width] of widths.entries()){
      const material=(row===0&&i===0)||(row===2&&i===widths.length-1)?mint:width>1||row===0?lilac:pale;
      const key=box(group,material,x+unit*width/2,.497,.268-.0255*row,unit*width-.0024,.011,.022,.002);
      ink.fillText(labels[i],(.256-key.position.x)*4000,51+row*102,unit*width*2900);
      if((row>0&&row<4&&width===1)||width===5.8){
        key.material=material.clone();
        caps.set(labels[i],{key,base:material.color,x:group.position.x+key.position.x,z:key.position.z});
      }
      x+=width*unit;
    }
  }
  const print=new CanvasTexture(sheet);print.colorSpace=SRGBColorSpace;
  const legend=put(group,new PlaneGeometry(.302,.1275),
    new MeshBasicMaterial({map:print,transparent:true,depthWrite:false}),.105,.5028,.217);
  legend.rotation.x=-Math.PI/2;
  return caps;
}

// 精确积分临界阻尼弹簧。手臂改向时保留速度，低帧率下也不会越过目标。
function spring(initial){
  let value=initial,velocity=0;
  return (goal,dt,rate)=>{
    const delta=value-goal,slope=velocity+rate*delta,k=Math.exp(-dt*rate);
    value=goal+(delta+slope*dt)*k;
    velocity=(velocity-slope*rate*dt)*k;
    return value;
  };
}
// 模型指骨的编号顺序为拇、食、无名、中、小。按盲打分区分配键位。
const rows=[['▬','JUHM','LO.','KI,',';P'],['▬','FRGVT','SWX','DEC','AQZ']];
// 只为画面安排落指顺序。真实输入只传来节奏，不含字符。
const pattern=['F','I','O','S','D','J','A','▬','L','R','K','E',';','M','S',
  'D','U','A','K','L','C','▬','F','J','W','I',';','R','O','S','D','M','A','K'];
const handOf=(key,step)=>key==='▬' ? (step<15?0:1) : Number(rows[1].some(group=>group.includes(key)));
function typingHand(caps,index){
  const sign=index===0?-1:1,home=index===0?-.063:.084;
  const rock=spring(0);
  const digits=rows[index].map((zone,i)=>{
    const key=caps.get(zone[0]);
    const x=i===0?(index===0?-.007:.028):key.x;
    return {zone,key,x,z:key.z,started:-10,duration:.29};
  });
  function strike(time,label,step){
    const d=digits.find(item=>item.zone.includes(label));
    d.key=caps.get(label);d.started=time;
    d.duration=[.255,.286,.241,.304,.268][step%5];
  }
  function pose(t,dt,weight){
    let pressure=0;
    const strokes=digits.map(({key,x:restX,z:restZ,started,duration},i)=>{
      const p=(t-started)/duration,ramp=(a,b)=>ease((p-a)/(b-a));
      // 键帽到底后停留约 77 至 97 毫秒。抬指可和下一根手指的预备动作重叠。
      const extend=(ramp(0,.26)-ramp(.7,1.19))*weight;
      const bend=(ramp(.14,.32)-ramp(.66,.89))*weight;
      const contact=(ramp(.24,.33)-ramp(.65,.76))*weight;
      const lift=(ramp(0,.14)-ramp(.14,.32)+.63*(ramp(.66,.87)-ramp(.87,1.14)))*weight;
      const dx=i===0?0:key.x-restX,dz=key.z-restZ;
      pressure+=[-.7,-.44,.55,.12,1][i]*bend;
      if(contact>0){
        key.key.position.y=.497-.004*contact;
        key.key.material.color.lerp(accent,contact);
      }
      return {restX,restZ,dx,dz,extend,bend,contact,lift};
    });
    // 掌根固定在腕托上。按键只改变手指关节和掌心的轻微侧倾。
    const roll=sign*(.018+.023*rock(pressure,dt,26));
    const targets=strokes.map(({restX,restZ,dx,dz,extend,bend,contact,lift},i)=>{
      const height=[.005,.004,.0035,.003,.005][i]+.0006*Math.sin(t*3+1.9*i+index);
      const offset=[.001,-.004,-.001,.006,-.01][i];
      // 远排用靠近掌根的一侧触键，近排给弯曲的指腹留出厚度。
      const landing=i===4?-.003:dz>0?-.0035:0;
      const pad=i===0||i===4 ? .0012 : dz<0 ? .0018 : 0;
      return v(restX+dx*extend,keyTop+(pad-.004)*contact+(height+.005*lift)*(1-bend),
        restZ+dz*extend+mix(offset,landing,extend)-.004*lift);
    });
    return {at:v(home,.516,.143),targets,roll,aim:-sign*.155,mouse:0,arc:0};
  }
  return {strike,pose};
}

// 在桌面坐标系中求解上臂和前臂。肘部外展，袖子下沿贴近桌垫。
function arm(nodes,side,table){
  const name='Bip001 '+side,sign=side==='L'?1:-1;
  const upper=nodes.get(name+' UpperArm'),fore=nodes.get(name+' Forearm'),hand=nodes.get(name+' Hand');
  const twist=nodes.get(name+'UpArmTwist'),sleeve=nodes.get(name+' ForeTwist');
  const fingers=[0,1,3,2,4].map(id=>{
    const base=nodes.get(name+' Finger'+id),tip=nodes.get(name+' Finger'+id+'1');
    const pad=[.017,.021,.022,.022,.0165][id];
    return {id,base,tip,pad,baseRest:base.quaternion.clone(),tipRest:tip.quaternion.clone()};
  });
  const a=fore.position.length(),b=hand.position.length();
  const parent=new Quaternion(),q=new Quaternion(),matrix=new Matrix4();
  function rotation(dir,normal){
    const across=v().crossVectors(dir,normal).normalize();
    const down=v().crossVectors(across,dir).normalize();
    return q.setFromRotationMatrix(matrix.makeBasis(dir,down,across));
  }
  function orient(bone,world){
    bone.parent.getWorldQuaternion(parent);
    bone.quaternion.copy(parent.invert()).multiply(world);
    bone.updateWorldMatrix(false,false);
  }
  const palm=new Quaternion(),invPalm=new Quaternion(),axis=v(1,0,0);
  // 在掌心的局部坐标中逐根求解两节手指。保留手套骨骼的扭转和长度。
  function joint(rest,dir){
    const old=axis.clone().applyQuaternion(rest);
    return new Quaternion().setFromUnitVectors(old,dir).multiply(rest);
  }
  function plant({id,base,tip,pad,baseRest,tipRest},target){
    const end=target.sub(base.position);
    const first=tip.position.length();
    const length=clip(end.length(),Math.abs(first-pad)+.001,first+pad-.0001);
    end.normalize();
    const along=(first*first-pad*pad+length*length)/(2*length);
    const pole=id===0?v(.55,-.78,sign*.04):v(.93,-.84,0);
    pole.addScaledVector(end,-pole.dot(end)).normalize();
    const knuckle=end.clone().multiplyScalar(along)
      .addScaledVector(pole,Math.sqrt(Math.max(0,first*first-along*along)));
    const distal=end.multiplyScalar(length).sub(knuckle).normalize();
    const root=joint(baseRest,knuckle.normalize());
    const last=joint(tipRest,distal.applyQuaternion(root.clone().invert()));
    base.quaternion.copy(root);
    tip.quaternion.copy(last);
  }
  return ({at,targets,roll,aim,mouse,arc},chin=0)=>{
    palm.copy(rotation(v(aim,-.061+.06*arc+.24*mouse,1).normalize(),v(roll,-1,0)));
    invPalm.copy(palm).invert();
    for(const digit of fingers){
      const local=targets[digit.id].sub(at).applyQuaternion(invPalm);
      if(chin){
        const curl=digit.id===0?v(.016,.018,0):v(.032,.013+.002*digit.id,0);
        local.lerp(curl.add(digit.base.position),chin);
      }
      plant(digit,local);
    }
    if(chin){
      const cheek=nodes.get('Bip001 Head').localToWorld(v(-.046,.111,.093));
      at.lerp(table.worldToLocal(cheek),chin);
      const curve=4*chin*(1-chin);
      at.x+=.038*curve;at.y+=.028*curve;at.z+=.025*curve;
      palm.slerp(rotation(v(-.71,.69,-.14).normalize(),v(-.4,-.5,-1)),chin);
    }
    const shoulder=table.worldToLocal(upper.getWorldPosition(v())),toward=at.clone().sub(shoulder);
    const d=clip(toward.length(),.042,a+b-.0001);
    toward.normalize();
    const along=(a*a-b*b+d*d)/(2*d);
    const radius=Math.sqrt(Math.max(0,a*a-along*along));
    const elbow=shoulder.clone().addScaledVector(toward,along);
    const out=v(0,1,0).cross(toward).normalize();
    const rise=toward.clone().cross(out);
    const lift=clip((.496+.0038*mouse+.011*arc-elbow.y)/rise.y,-radius,radius);
    elbow.addScaledVector(rise,lift).addScaledVector(out,sign*Math.sqrt(Math.max(0,radius*radius-lift*lift)));
    const wrist=shoulder.clone().addScaledVector(toward,d);
    const up=elbow.clone().sub(shoulder).normalize(),lower=wrist.sub(elbow).normalize();
    const sideAxis=v().crossVectors(lower,up).normalize().multiplyScalar(sign);
    orient(upper,rotation(up,v().crossVectors(sideAxis,up)).premultiply(table.quaternion));
    twist.quaternion.copy(upper.quaternion);
    orient(fore,rotation(lower,v(.46*mix(sign*.018,roll,mouse),-1,-.54*chin)).premultiply(table.quaternion));
    sleeve.quaternion.copy(fore.quaternion);
    orient(hand,palm.premultiply(table.quaternion));
  };
}
// 预演分成打字、移动鼠标和继续打字三段。时间取两页共用的时钟。
const demoTaps=[.16,.33,.46,.77,.91,1.09,1.24,1.47,1.84,2.00,2.15,2.45,2.62,2.84,3.15,
  6.84,7.04,7.20,7.42,7.57,7.75,7.95,8.33,8.46,8.63,8.84,9.04,9.23,9.38,9.63];
function activity(hands){
  let lastMode='idle',lastStroke=-1,returningUntil=-1;
  let previous=null,next=0,clickQueued=false,buttonUntil=-10;
  function type(step,time){
    const key=pattern[step%pattern.length];
    hands[handOf(key,step%pattern.length)].strike(time,key,step);
  }
  return (time,signal)=>{
    const mode=Array.isArray(signal)?'follow':typeof signal==='number'?'demo':signal;
    if(mode!==lastMode){
      lastMode=mode;previous=null;next=0;lastStroke=-1;returningUntil=buttonUntil=-10;clickQueued=false;
    }
    let x=0,y=0,down=false,usingMouse=false;
    if(mode==='demo'){
      const t=(time-(typeof signal==='number'?signal:0))%10;
      const stroke=demoTaps.findLastIndex(at=>t>=at);
      if(stroke>=0&&stroke!==lastStroke&&t-demoTaps[stroke]<.15){
        type(stroke,time-(t-demoTaps[stroke]));
      }
      lastStroke=stroke;
      usingMouse=t>=3.62&&t<6.43;
      const sweep=(a,b)=>ease((t-a)/(b-a));
      x=-.8*sweep(4,4.43)+1.42*sweep(4.76,5.32)-.52*sweep(5.9,6.3);
      y=.66*sweep(4,4.38)-1.21*sweep(4.76,5.22)+.61*sweep(5.88,6.25);
      down=(t>4.45&&t<4.58)||(t>5.38&&t<5.50)||(t>5.61&&t<5.73);
    }else if(mode==='follow'){
      x=signal[0];y=signal[1];down=!!signal[4];
      const hit=previous?signal[2]!==previous[2]:signal[3]===1;
      usingMouse=signal[5];
      if(previous?.[5]&&!usingMouse)returningUntil=time+.32;
      if(hit&&!down&&signal[3]!==2){
        // 右手握鼠标或仍在回程时，只让左手敲键。
        if(usingMouse||time<returningUntil){
          while(handOf(pattern[next%pattern.length],next%pattern.length)!==1)next++;
        }
        type(next++,time);
      }
      previous=signal;
    }
    if(down)clickQueued=true;
    return {x,y,usingMouse,click(grip){
      if(!usingMouse)clickQueued=false;
      if(clickQueued&&grip>.89){buttonUntil=time+.079;clickQueued=false}
      return time<buttonUntil;
    }};
  };
}
root.createDesk=function(scene,nodes){
  const table=new Group();
  // 绕桌垫中心倾斜，手腕目标和桌面共用同一坐标系。
  const pivot=v(0,.471,.217);
  table.rotation.x=.28;
  table.position.copy(v(0,.528,.258)).sub(pivot.applyQuaternion(table.quaternion));
  scene.add(table,new HemisphereLight(0xfffaff,0xbdb6ec,1.88));
  const lamp=new DirectionalLight(0xfff8f4,1.78);lamp.position.set(-2,4,3);scene.add(lamp);
  box(table,surface(0x8783b6),0,.445,.182,.70,.035,.327,.013);
  box(table,surface(0xdedcf9),0,.462,.182,.703,.016,.329,.007);
  const pad=put(table,new PlaneGeometry(.607,.274),matTexture(),-.002,.471,.176);
  pad.rotation.x=-Math.PI/2;
  const rest=put(table,new SphereGeometry(1,48,18,0,2*Math.PI,0,Math.PI/2),surface(0x8b85ba),.011,.471,.118);
  rest.scale.set(.124,.026,.046);
  const mouse=new Group();table.add(mouse);
  const shadow=new OffscreenCanvas(96,96);
  const shade=shadow.getContext('2d'),gradient=shade.createRadialGradient(48,48,17,48,48,48);
  gradient.addColorStop(0,'#1a133bee');gradient.addColorStop(.62,'#18133699');gradient.addColorStop(1,'#17123300');
  shade.fillStyle=gradient;shade.fillRect(0,0,96,96);
  const contact=put(table,new PlaneGeometry(.121,.161),new MeshBasicMaterial({
    map:new CanvasTexture(shadow),transparent:true,depthWrite:false}),0,.4714,0);
  contact.rotation.x=-Math.PI/2;
  const shadows=[0,1].map(()=>{
    const material=contact.material.clone();
    const wrist=put(table,new PlaneGeometry(.102,.085),material,0,.4715,0);
    const palm=put(table,new PlaneGeometry(.108,.091),material,0,keyTop+.0006,0);
    wrist.rotation.x=palm.rotation.x=-Math.PI/2;
    return ({at,mouse,arc})=>{
      material.opacity=.39*(1-mouse)*(1-arc);
      wrist.position.set(at.x+Math.sign(at.x)*.053,.4715,at.z-.036);
      palm.position.set(at.x,keyTop+.0006,Math.max(.19,at.z+.07));
    };
  });
  const silver=surface(0xf8f6ff);
  const mouseBody=put(mouse,new SphereGeometry(1,28,18),silver,0,.002,0);
  mouseBody.scale.set(.042,.032,.061);
  box(mouse,surface(0x7668a9),0,.024,.036,.006,.008,.021);
  const indicator=box(mouse,flat(0xaca5ff),0,.023,.044,.004,.005,.013);
  // 鼠标离手时仍能看清左右按键、滚轮和接缝。
  box(mouse,surface(0xa29ccb),0,.033,.011,.002,.002,.027,.001).rotation.x=.11;
  const keys=keyboard(table),left=arm(nodes,'L',table),right=arm(nodes,'R',table);
  const hands=[typingHand(keys,0),typingHand(keys,1)],decode=activity(hands);
  const slide=spring(0),travel=spring(0),grasp=spring(0),button=spring(0);
  let last=0;
  return function update(time,signal,chin=0){
    const dt=clip(time-last,0,.1);last=time;
    const input=decode(time,signal);
    const grip=grasp(input.usingMouse?1:0,dt,input.usingMouse?15:14);
    const arc=4*grip*(1-grip);
    const press=button(input.click(grip)?1:0,dt,55);
    const touch=ease((grip-.72)/.25);
    const px=slide(input.x*touch,dt,25),py=travel(input.y*touch,dt,25);
    const x=-.213+.022*px,z=.201-.022*py;
    mouse.position.set(x,.471,z);
    contact.position.set(x+.004,.4714,z+.005);
    indicator.material.color.setHex(press>.3?0x6bfff2:0xaca5ff);
    for(const cap of keys.values()){
      cap.key.position.y=.497;
      cap.key.material.color.copy(cap.base);
    }
    const a=hands[0].pose(time,dt,1-ease(grip*2)),b=hands[1].pose(time,dt,1-ease(chin*3));
    // 指尖从键帽连续过渡到鼠标弧面，食指点击时腕部保持不动。
    const lift=v(0,.028*arc,-.021*arc);
    const gripPoints=[v(x+.039,.484,z-.019),v(x+.015,.504-.004*press,z+.023),
      v(x-.024,.498,z+.012),v(x-.005,.502,z+.023),v(x-.037,.489,z+.002)];
    a.targets.forEach((target,i)=>target.lerp(gripPoints[i],grip).add(lift));
    a.at.lerp(v(x+.013,.505,z-.071),grip).add(lift);
    a.aim=mix(a.aim,-.18+.07*px,grip);
    a.roll=mix(a.roll,-.025,grip)-.24*arc;
    a.arc=arc;a.mouse=grip;
    shadows[0](a);shadows[1](b);
    right(a);left(b,chin);
  };
};
})(globalThis);
