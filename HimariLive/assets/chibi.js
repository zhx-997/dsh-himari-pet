(function(root){
'use strict';
const {clip,ease,mix}=Motion;
const {AnimationMixer,BackSide,MeshBasicMaterial,ShaderMaterial,Scene,OrthographicCamera,
  Quaternion,Euler,WebGLRenderer,SkinnedMesh,GLTFLoader}=H3;

function snapshot(bone){
  return {p:bone.position.clone(),q:bone.quaternion.clone(),s:bone.scale.clone()};
}
function pose(bone,a,b,t){
  bone.position.lerpVectors(a.p,b.p,t);
  bone.quaternion.slerpQuaternions(a.q,b.q,t);
  bone.scale.lerpVectors(a.s,b.s,t);
}

// 沿模型背面法线描边。宽度随输出分辨率变化，眼睛、嘴和光环保留原贴图。
function outlineMaterial(){
  return new ShaderMaterial({side:BackSide,polygonOffset:true,polygonOffsetFactor:1,polygonOffsetUnits:1,
    vertexShader:`
      #include <common>
      #include <skinning_pars_vertex>
      void main(){
        vec3 transformed = position;
        vec3 objectNormal = normal;
        #include <skinbase_vertex>
        #include <skinnormal_vertex>
        #include <skinning_vertex>
        #include <project_vertex>
        vec2 n = (normalMatrix * objectNormal).xy;
        gl_Position.xy += n * (0.003 / max(length(n),0.005)) * gl_Position.w;
      }`,
    fragmentShader:`void main(){ gl_FragColor = vec4(0.14,0.105,0.21,1.0); }`
  });
}

root.mountChibi=async function(canvas,size){
  const gltf=await new GLTFLoader().loadAsync('/assets/Himari.glb');
  const model=gltf.scene,scene=new Scene();
  scene.add(model);
  const camera=new OrthographicCamera(-1,1,1,-1,.1,12);
  const renderer=new WebGLRenderer({canvas,antialias:true,alpha:true,preserveDrawingBuffer:true});
  renderer.setSize(size,size,false);
  renderer.setClearColor(0,0);
  const nodes=new Map(),mouths=new Map(),outlined=[];
  model.traverse(o=>{
    const name=o.userData.name;
    if(name)nodes.set(name,o);
    if(!o.isMesh)return;
    // GLB 包含动画中收起的道具，静态包围盒不能用来裁剪蒙皮模型。
    o.frustumCulled=false;
    const old=o.material;
    if(!/^CH0332_(Body|Hair|Eyebrow|EyeMouth|Face|Halo)(_|$)/.test(old.name)||name==='CH0332_Prop_Outline'){
      o.visible=false;
      return;
    }
    if(!old.map)throw Error('模型贴图未加载 '+old.name);
    const mouth=name?.startsWith('Mouth_');
    o.material=new MeshBasicMaterial({name:old.name,map:old.map,color:old.color,
      side:old.side,toneMapped:false,alphaTest:mouth ? .01 : old.alphaTest,
      transparent:!!mouth,depthWrite:!mouth});
    if(mouth){
      mouths.set(name,o);
      o.renderOrder=3;
    }else if(o.isSkinnedMesh&&['CH0332_Body','CH0332_Hair'].includes(old.name)){
      outlined.push(o);
    }
    old.dispose();
  });
  const ink=outlineMaterial();
  for(const part of outlined){
    const edge=new SkinnedMesh(part.geometry,ink);
    edge.bind(part.skeleton,part.bindMatrix);
    edge.frustumCulled=false;
    edge.renderOrder=-1;
    part.add(edge);
  }

  const idle=gltf.animations.find(a=>a.name==='Cafe_Idle');
  const head=nodes.get('Bip001 Head'),lip=nodes.get('bone_mouth');
  if(!idle||!head||!lip||mouths.size!==10)throw Error('需要临战日鞠的原始 GLB 模型');
  const mixer=new AnimationMixer(model);
  mixer.clipAction(idle).play();
  const eyes=[];
  // 镜像预览中模型右眼位于画面左侧，与大日鞠的 l、r 通道一致。
  for(const [side,key] of [['R','l'],['L','r']]){
    const parts=['bone_eye_D_'+side,'bone_eye_D_'+side+'_01','bone_eye_D_'+side+'_02',
      'eye_'+side,'eye_'+side+'_1','eye_'+side+'_2','Xtra_eyeblow'+side+'1',
      'Xtra_eyeblow'+side+'2','Xtra_eye'+side];
    for(const part of parts){
      const bone=nodes.get('Bip001 '+part);
      if(!bone)throw Error('缺少眼部骨骼 '+part);
      eyes.push({bone,key,brow:part.startsWith('Xtra_eyeblow'),iris:part==='Xtra_eye'+side});
    }
  }
  // 取原模型 Cafe_Idle 的睁眼和闭眼姿态，再按每只眼的开合程度插值。
  mixer.setTime(0);
  const desk=createDesk(scene,nodes);
  const body=createSeatedBody(nodes);
  const halo=nodes.get('HaloRoot'),baseHalo=snapshot(halo);
  const hair=['FL','FR','L','R','BL','BR'].map((id,i)=>{
    const bone=nodes.get('bone_hair_'+id+'_01');
    return {bone,weight:[.012,.012,.035,.035,.060,.060][i],offset:new Quaternion()};
  });
  let lastTime=0,lagYaw=0,lagPitch=0;
  const lipBase=snapshot(lip);
  for(const eye of eyes)eye.open=snapshot(eye.bone);
  mixer.setTime(449/60);
  for(const eye of eyes)eye.shut=snapshot(eye.bone);
  const angles=new Euler();
  function face(p){
    const smile=clip(p.smile);
    for(const {bone,open,shut,key,iris,brow} of eyes){
      const closed=1-clip(p[key])*(1-.08*smile);
      pose(bone,open,shut,brow?closed*.25:closed);
      if(brow)bone.position.x+=p.brow*.011;
      if(iris){
        bone.position.z+=.007*p.gx*(1-closed);
        bone.position.x-=.004*p.gy*(1-closed);
      }
    }
    const open=ease((p.mouth-.012)/.15),wide=ease((smile-.1)/.55);
    const round=clip(-p.width);
    lip.position.copy(lipBase.p);
    lip.quaternion.copy(lipBase.q);
    lip.scale.copy(lipBase.s);
    lip.scale.x*=mix(1,.40+.98*p.mouth,open);
    lip.scale.z*=1+.19*p.width-.30*round*open;
    for(const [name,mesh] of mouths){
      let weight=0;
      if(name==='Mouth_300')weight=(1-open)*(1-wide);
      if(name==='Mouth_100')weight=(1-open)*wide;
      if(name==='Mouth_605')weight=open;
      mesh.visible=weight>.002;
      mesh.morphTargetInfluences[0]=0;
      mesh.material.opacity=weight;
    }
  }
  return {canvas,gpu:true,render(p,time,zoom,signal){
    // 两页共用系统时钟，让发梢、身体和光环同步。面部始终由输入驱动。
    const dt=clip(time-lastTime,0,.1);lastTime=time;
    for(const part of hair)part.bone.quaternion.premultiply(part.offset.invert());
    mixer.setTime(time%idle.duration);
    model.position.set(.034*p.x,-.017*p.y,0);
    model.rotation.y=0;
    body(p,time,dt);
    face(p);
    lagYaw=mix(lagYaw,p.yaw,1-Math.exp(-dt*8));
    lagPitch=mix(lagPitch,p.pitch,1-Math.exp(-dt*9));
    for(const part of hair){
      part.offset.setFromEuler(angles.set(0,(lagYaw-p.yaw)*part.weight,
        (lagPitch-p.pitch)*part.weight,'XYZ'));
      part.bone.quaternion.premultiply(part.offset);
    }
    halo.position.copy(baseHalo.p);
    halo.position.x+=-.043+.005*Math.sin(time*2.2);
    halo.position.z+=.024*(lagYaw-p.yaw);
    halo.scale.copy(baseHalo.s).multiplyScalar(.89);
    desk(time,signal,p.chin);
    const half=.394*1.07/zoom,center=.388+half;
    camera.left=-half;camera.right=half;camera.top=half;camera.bottom=-half;
    camera.position.set(0,center+1.09,4);
    camera.lookAt(0,center,0);
    camera.updateProjectionMatrix();
    renderer.render(scene,camera);
  }};
};
// 桌前坐姿以咖啡厅动画的首帧为基准，肩膀不跟随原动画的摆臂。
function createSeatedBody(nodes){
  const head=nodes.get('Bip001 Head'),axes=new Quaternion(.5,.5,.5,.5);
  const joints=['Spine','Spine1','Neck','L Clavicle','R Clavicle'].map(name=>{
    const bone=nodes.get('Bip001 '+name);
    return {bone,base:snapshot(bone)};
  });
  const parent=new Quaternion(),delta=new Quaternion(),angles=new Euler();
  function turn(index,pitch,yaw,roll){
    const {bone,base}=joints[index];
    bone.parent.getWorldQuaternion(parent);
    delta.setFromEuler(angles.set(pitch,yaw,roll,'YXZ'));
    bone.position.copy(base.p);
    bone.quaternion.copy(parent).invert().multiply(delta).multiply(parent).multiply(base.q);
  }
  let follow=0;
  return (p,t,dt)=>{
    follow=mix(follow,p.yaw,1-Math.exp(-dt*5.2));
    const breathe=.008*Math.sin(t*1.52);
    const bend=.23*p.lean+.108*p.focus+.048*p.chin-.128*p.stretch+.35*p.nap+breathe;
    const tilt=-.068*p.roll-.061*p.chin;
    const raise=.20*p.stretch-.075*p.relax-.05*Math.max(0,-p.lean)+.035*p.focus;
    turn(0,.53*bend,.047*follow,.42*tilt);
    turn(1,.47*bend,.082*follow,.58*tilt);
    turn(2,.105*p.pitch,.079*p.yaw,-.075*p.roll);
    turn(3,0,0,raise+.061*p.chin);
    turn(4,0,0,-raise);
    // 头部用绝对朝向，避免肩颈跟随时重复叠加面捕角度。
    head.parent.getWorldQuaternion(parent);
    delta.setFromEuler(angles.set(.21*p.pitch-.217+.25*p.nap,.40*p.yaw,-.21*p.roll,'YXZ'));
    head.quaternion.copy(parent.invert()).multiply(delta).multiply(axes);
  };
}
root.createSeatedBody=createSeatedBody;
})(globalThis);
