/* Shared by the preview and the transparent browser source. */
(function (root){
'use strict';
async function mountPortrait(size){
  const img=document.getElementById('still');
  await img.decode();
  let canvas=document.getElementById('model'), rig;
  canvas.width=canvas.height=size;
  try{rig=new Rig(canvas,img)}
  catch(e){
    console.warn('WebGL not available. Using software rendering.',e);
    const c=canvas.cloneNode(false);
    canvas.replaceWith(c);canvas=c;rig=new Rig(canvas,img,true);
  }
  if(!rig.gpu&&size>750)canvas.width=canvas.height=750;
  rig.render(Motion.rest(),0,1.07);
  canvas.addEventListener('webglcontextlost',e=>e.preventDefault());
  canvas.addEventListener('webglcontextrestored',()=>{
    rig=new Rig(canvas,img);
  });
  return {canvas,get gpu(){return rig.gpu},render:(...args)=>rig.render(...args)};
}
root.mountAvatars=async function(size){
  const [chibi,portrait]=await Promise.all([
    root.mountChibi(document.getElementById('chibi'),size),mountPortrait(size)
  ]);
  const skins={chibi,portrait};
  let current=chibi;
  return {
    get canvas(){return current.canvas},
    get gpu(){return current.gpu},
    render(pose,t,zoom,skin,signal){
      current=skins[skin];
      current.render(pose,performance.timeOrigin*.001+t,zoom,signal);
      if(current.canvas.hidden){
        chibi.canvas.hidden=current!==chibi;
        portrait.canvas.hidden=current!==portrait;
      }
    }
  };
};
})(globalThis);
