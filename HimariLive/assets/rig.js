/* Himari • orthographic, articulated portrait renderer.
   Source-space control points are specific to the 1254 px frontal painting.
   Both rendering paths project the same 3D vertices. No desktop/screen input. */
(function(root){
'use strict';
const N=1254, {ease,clip}=Motion;
const smooth=(a,b,x)=>ease((x-a)/(b-a));
function geometry(){
  const n=70, cols=n+1;
  const uv=new Float32Array(cols*cols*2), indices=[], bones=[];
  for(let j=0;j<=n;j++){
    for(let i=0;i<=n;i++){
      const k=j*cols+i,x=N*i/n,y=N*j/n;
      uv[k*2]=x/N;uv[k*2+1]=y/N;
      if(i<n&&j<n)indices.push(k,k+1,k+cols,k+1,k+cols+1,k+cols);
      // Rigid crown and visor. The curved facial surface starts below the
      // visor. A short bridge joins the nose to the ellipsoid of the cheeks.
      const X=x-628,Y=y-676;
      const face=smooth(527,654,y)*(1-smooth(804,934,y));
      const forward=116*Math.exp(-.9*((X/213)**2+(Y/225)**2));
      const bridge=24*Math.exp(-(((x-628)/41)**2)-((y-733)/51)**2);
      const depth=131+face*forward+bridge;
      const neck=1-smooth(753,1092,y);
      const collar=1-smooth(854,1248,y);
      const jaw=(1-smooth(41,130,Math.abs(X)))*smooth(796,850,y)*(1-smooth(884,910,y));
      const brow=(1-smooth(46,94,Math.abs(Math.abs(X)-119)))*(1-smooth(12,49,Math.abs(y-582)));
      bones.push({x,y,X,Y,depth,neck,collar,jaw,brow});
    }
  }
  return {uv,idx:new Uint16Array(indices),bones,xy:new Float32Array(uv.length)};
}
function pose(m,p,t,zoom){
  const ax=.19*p.yaw,ay=.133*p.pitch,az=.13*p.roll;
  const cx=Math.cos(ax),sx=Math.sin(ax),cy=Math.cos(ay),sy=Math.sin(ay),cz=Math.cos(az),sz=Math.sin(az);
  const dy=17*p.y,dx=29*p.x,breathe=2.7*Math.sin(t*1.50);
  const sc=zoom/1404;
  let k=0;
  for(const a of m.bones){
    const x=a.X*cx+a.depth*sx,z=a.depth*cx-a.X*sx;
    const localY=a.Y + a.jaw*p.mouth*5.5 - a.brow*p.brow*6;
    const y=localY*cy+z*sy;
    const turnX=x*cz-y*sz,turnY=x*sz+y*cz;
    const X=a.x+a.neck*(turnX-a.X)+dx*(.77*a.neck+.23*a.collar);
    const Y=a.y+a.neck*(turnY-a.Y)+dy*(.77*a.neck+.23*a.collar)-a.collar*breathe;
    // Frame is anchored at the bottom at normal zoom. At closer zoom,
    // progressively recenter on her eyes rather than cutting off her chin.
    m.xy[k++]=.5+(X-627)*sc;
    m.xy[k++]=1+(Y-N)*sc+Math.max(0,zoom-1)*.315;
  }
}
function drawGL(canvas,img,m){
  const gl=canvas.getContext('webgl',{alpha:true,antialias:false,premultipliedAlpha:true,
    depth:false,stencil:false,preserveDrawingBuffer:true,powerPreference:'low-power'});
  if(!gl)return null;
  const program=gl.createProgram();
  function shader(type,source){
    const s=gl.createShader(type);gl.shaderSource(s,source);gl.compileShader(s);
    if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));
    gl.attachShader(program,s);
  }
  shader(gl.VERTEX_SHADER,'attribute vec2 coord, art; varying vec2 uv; void main(){ uv=art; gl_Position=vec4(coord.x*2.-1.,1.-coord.y*2.,0.,1.);}');
  shader(gl.FRAGMENT_SHADER,'precision highp float; varying vec2 uv; uniform sampler2D base,face; void main(){vec2 a=(uv*1254.-vec2(376.,552.))/vec2(504.,330.); vec4 b=texture2D(base,uv); vec4 f=texture2D(face,a);vec2 e=min(a,1.-a);float w=smoothstep(0.,.015,min(e.x,e.y));vec4 c=mix(b,f,w);float alpha=clamp((255.*c.a-5.)/244.,0.,1.);gl_FragColor=vec4(c.rgb*(alpha/max(.00001,c.a)),alpha);}');
  gl.linkProgram(program);
  if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
  gl.useProgram(program);
  function attrib(name,arr){
    const v=gl.createBuffer(),id=gl.getAttribLocation(program,name);
    gl.bindBuffer(gl.ARRAY_BUFFER,v);gl.bufferData(gl.ARRAY_BUFFER,arr,gl.DYNAMIC_DRAW);
    gl.vertexAttribPointer(id,2,gl.FLOAT,false,0,0);gl.enableVertexAttribArray(id);return v;
  }
  attrib('art',m.uv);
  const pos=attrib('coord',m.xy);
  const ib=gl.createBuffer();gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ib);
  gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,m.idx,gl.STATIC_DRAW);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true);
  for(let i=0;i<2;i++){
    gl.activeTexture(gl.TEXTURE0+i);gl.bindTexture(gl.TEXTURE_2D,gl.createTexture());
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
    for(const id of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,id,gl.CLAMP_TO_EDGE);
    if(i===0)gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,img);
    else gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,Express.W,Express.H,0,gl.RGBA,gl.UNSIGNED_BYTE,null);
    gl.uniform1i(gl.getUniformLocation(program,i?'face':'base'),i);
  }
  return function render(atlas){
    gl.viewport(0,0,canvas.width,canvas.height);
    gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);
    gl.bufferSubData(gl.ARRAY_BUFFER,0,m.xy);
    gl.texSubImage2D(gl.TEXTURE_2D,0,0,0,gl.RGBA,gl.UNSIGNED_BYTE,atlas);
    gl.drawElements(gl.TRIANGLES,m.idx.length,gl.UNSIGNED_SHORT,0);
  };
}
// CPU triangle rasterizer for OBS/CEF configurations without WebGL.
// Interpolate the four colour channels in packed pairs, with 8-bit weights.
function drawCPU(canvas,img,m){
  const g=canvas.getContext('2d',{alpha:true,willReadFrequently:true});
  const base=document.createElement('canvas');base.width=base.height=N;
  const b=base.getContext('2d',{willReadFrequently:true});b.drawImage(img,0,0);
  const data=b.getImageData(0,0,N,N),tex=new Uint32Array(data.data.buffer);
  const {X,Y,W,H}=Express,pp=m.xy,uv=m.uv,is=m.idx;
  let frame,pixels;
  // Camera feeds and bright overlays should not bleed through the
  // opaque centre of the portrait. Preserve partial coverage at fine edges.
  const coverage=Uint8Array.from({length:256},(_,i)=>Math.round(255*clip((i-5)/244)));
  const mask=0x00ff00ff;
  function bilerp(a,b,w){
    return (((((a&mask)*(256-w)+(b&mask)*w)>>>8)&mask) |
            ((((a>>>8)&mask)*(256-w)+((b>>>8)&mask)*w)&0xff00ff00));
  }
  return function render(atlas){
    const L=canvas.width;
    if(!frame||frame.width!==L){frame=g.createImageData(L,L);pixels=new Uint32Array(frame.data.buffer)}
    const layer=atlas.getContext('2d').getImageData(0,0,W,H);
    const patch=new Uint32Array(layer.data.buffer);
    for(let y=0;y<H;y++)tex.set(patch.subarray(y*W,y*W+W),N*(Y+y)+X);
    pixels.fill(0);
    for(let j=0;j<is.length;j+=3){
      const A=is[j]*2,B=is[j+1]*2,C=is[j+2]*2;
      const x0=pp[A]*L-.5,x1=pp[B]*L-.5,x2=pp[C]*L-.5,y0=pp[A+1]*L-.5,y1=pp[B+1]*L-.5,y2=pp[C+1]*L-.5;
      const left=Math.max(0,Math.ceil(Math.min(x0,x1,x2))),top=Math.max(0,Math.ceil(Math.min(y0,y1,y2)));
      const right=Math.min(L-1,Math.floor(Math.max(x0,x1,x2))),bot=Math.min(L-1,Math.floor(Math.max(y0,y1,y2)));
      const dx1=x1-x0,dy1=y1-y0,dx2=x2-x0,dy2=y2-y0,det=dx1*dy2-dx2*dy1;
      if(det<.0001)continue;
      const un=uv[A]*N-.5,vn=uv[A+1]*N-.5,u1=(uv[B]-uv[A])*N,u2=(uv[C]-uv[A])*N,
            v1=(uv[B+1]-uv[A+1])*N,v2=(uv[C+1]-uv[A+1])*N;
      for(let y=top;y<=bot;y++){
        let s=((left-x0)*dy2-(y-y0)*dx2)/det,r=((y-y0)*dx1-(left-x0)*dy1)/det;
        for(let x=left;x<=right;x++,s+=dy2/det,r-=dy1/det){
          if(s<-.00001||r<-.00001||r+s>1.00001)continue;
          const u=clip(un+s*u1+r*u2,0,N-1.001),v=clip(vn+s*v1+r*v2,0,N-1.001);
          const a=u|0,b=v|0,k=b*N+a,wx=((u-a)*256)|0,wy=((v-b)*256)|0;
          const rgba=bilerp(bilerp(tex[k],tex[k+1],wx),bilerp(tex[k+N],tex[k+N+1],wx),wy);
          pixels[y*L+x]=(rgba&0xffffff)|(coverage[rgba>>>24]<<24);
        }
      }
    }
    g.putImageData(frame,0,0);
  };
}
class Rig{
  constructor(canvas,img,software=false){
    this.canvas=canvas;this.mesh=geometry();this.eyes=new Express.Expressions(img);
    this.draw=software?null:drawGL(canvas,img,this.mesh);
    this.gpu=!!this.draw;
    if(!this.draw)this.draw=drawCPU(canvas,img,this.mesh);
  }
  render(values,t,zoom=1){
    pose(this.mesh,values,t,zoom);this.draw(this.eyes.paint(values));
  }
}
root.Rig=Rig;
})(globalThis);
