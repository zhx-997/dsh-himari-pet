// When the controller is in the background, rAF is typically suspended.
// This worker never receives an image or a reference to the camera.
let timer;
onmessage=e=>{
  clearInterval(timer);
  if(e.data)timer=setInterval(()=>postMessage(0),e.data);
};
