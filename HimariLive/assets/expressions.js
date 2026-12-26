/* Local, hand-authored articulation in UV coordinates of the frontal portrait.
 * Independent iris apertures, lid curves, lash fans, lips, teeth and tongue. */
(function(root){
'use strict';
const {clip,mix,ease}=Motion;
const X=376,Y=552,W=504,H=330;
function grad(g,x1,y1,x2,y2,stops){
  const a=g.createLinearGradient(x1,y1,x2,y2);
  for(const [x,c] of stops)a.addColorStop(x,c);
  return a;
}
function eye(g,paint,openness,gazeX,gazeY,smile,flip){
  g.save();
  if(flip){g.translate(1257,0);g.scale(-1,1);gazeX=-gazeX}
  const dx=clip(gazeX,-1,1)*8,dy=clip(gazeY,-1,1)*4;
  // The eye socket does not move with the iris.
  if((dx||dy)&&openness>.05){
    g.save();
    g.globalAlpha=ease(Math.hypot(dx,dy)/1.4)*ease((openness-.05)/.3);
    g.beginPath();g.moveTo(455,659);g.bezierCurveTo(497,649,557,657,577,678);
    g.bezierCurveTo(563,690,518,689,490,687);g.quadraticCurveTo(471,684,455,659);g.clip();
    g.fillStyle=grad(g,0,653,0,690,[[0,'#b098ae'],[.43,'#f7f0f4'],[1,'#fff9fb']]);
    g.fillRect(450,650,134,44);
    g.translate(524+dx,663+dy);g.beginPath();g.ellipse(0,0,36.8,31,0,0,2*Math.PI);g.clip();
    if(flip){g.scale(-1,1);g.drawImage(paint,1257-524-41,633,82,61,-41,-30,82,61)}
    else g.drawImage(paint,483,633,82,61,-41,-30,82,61);
    g.restore();
  }
  const f=1-clip(openness);
  if(f>.012){
    // Paint only the socket. The bangs, cheek curl and beauty mark stay visible.
    g.save();
    g.globalAlpha=ease(f/.21);
    g.beginPath();g.moveTo(394,634);g.bezierCurveTo(422,643,432,636,449,628);
    g.bezierCurveTo(476,629,492,634,514,638);g.bezierCurveTo(547,642,572,653,590,679);
    g.quadraticCurveTo(561,697,468,693);g.lineTo(450,683);g.lineTo(436,664);
    g.lineTo(394,640);g.closePath();g.clip();
    g.beginPath();g.moveTo(387,610);g.lineTo(611,610);g.lineTo(611,692);
    g.quadraticCurveTo(584,682+13*f,556,668+28*f);
    g.bezierCurveTo(524,652+49*f,474,648+54*f,440,664+26*f);
    g.lineTo(391,660+27*f);g.closePath();g.clip();
    g.fillStyle=grad(g,418,0,586,0,[[0,'#e4cee9'],[.16,'#a88baa'],[.28,'#e8b7bb'],[.64,'#fbd0d2'],[1,'#fde2e3']]);g.fillRect(390,610,223,94);
    g.fillStyle=grad(g,0,626,0,696,[[0,'#eeb6bf00'],[.53,'#fedcdd78'],[1,'#fcc3bf26']]);g.fillRect(452,626,154,77);
    g.restore();
    g.save();g.globalAlpha=ease(f/.18);
    // Upper lid curves rotate around both corners as the eye closes.
    const y0=650+f*21,y1=642+f*(48-12*smile),y2=650+f*(43-8*smile),y3=680+f*1.3;
    g.beginPath();g.moveTo(453,y0-14);
    g.bezierCurveTo(496,y1-12,548,y2-11,576,y3-6);
    g.strokeStyle='#ac6c794d';g.lineWidth=1.8;g.stroke();
    g.beginPath();g.moveTo(401,y0-11);
    g.quadraticCurveTo(426,y0,445,y0-4);g.lineTo(431,y0-13);
    g.quadraticCurveTo(452,y0,468,y0-5);
    g.lineTo(455,y0-17);g.quadraticCurveTo(466,y0-6,486,y0-6);
    g.bezierCurveTo(506,y1-2,560,y2-4,585,y3);
    g.bezierCurveTo(550,y2+7,497,y1+12,458,y0+8);
    g.quadraticCurveTo(426,y0+6,401,y0-11);
    g.fillStyle=grad(g,0,y0-9,0,y0+19,[[0,'#231c32'],[.54,'#4d314b'],[1,'#6f4257']]);g.fill();
    g.strokeStyle='#43233e';g.lineWidth=.7;g.stroke();
    g.restore();
  }
  g.restore();
}
function lips(g,opening,smile,width){
  const m=clip(opening),s=clip(smile,-.6,1);
  if(m===0&&s===0)return;
  g.save();g.translate(628,803);
  g.globalAlpha=ease(Math.max(m/.115,Math.abs(s)/.21));
  const round=clip(-width)*ease(m/.22);
  const w=clip(35+7*s-4*m+12*width*ease(m/.18),16,56);
  const corner=-2-6*s+14*round,up=5-14*m-4*round,down=5+47*m;
  const shade=g.createRadialGradient(0,0,21,0,0,62);
  shade.addColorStop(0,'#fce4e5');shade.addColorStop(.60,'#fde4e5');shade.addColorStop(1,'#fde4e500');
  g.fillStyle=shade;g.fillRect(-64,-27,128,57);
  g.lineJoin='round';g.lineCap='round';
  g.beginPath();g.moveTo(-w,corner);
  g.bezierCurveTo(-(.62+.34*round)*w,up,(.62+.34*round)*w,up,w,corner);
  g.bezierCurveTo((.65+.31*round)*w,down,-(.65+.31*round)*w,down,-w,corner);g.closePath();
  g.fillStyle=grad(g,0,-8,0,37,[[0,'#512637'],[.52,'#863e4f'],[1,'#c35768']]);g.fill();
  g.strokeStyle="#93464d";g.lineWidth=1.6;g.stroke();
  if(m>.085){
    g.save();g.clip();
    g.beginPath();g.ellipse(1,down*.79,w*1.06,Math.max(1,m*20),0,0,2*Math.PI);
    g.fillStyle=grad(g,0,m*17,0,m*37,[[0,'#ee7d8d'],[1,'#ffadb3']]);g.fill();
    g.globalAlpha*=ease((m-.12)/.33)*(1-.9*round);
    g.beginPath();g.moveTo(-w,-21);g.lineTo(w,-21);g.lineTo(w,corner);
    g.quadraticCurveTo(0,up+7*m, -w,corner);g.fillStyle='#fff6f7';g.fill();g.restore();
  }
  g.beginPath();g.moveTo(-6,7+34*m);g.quadraticCurveTo(0,8+34*m,7,7+34*m);
  g.strokeStyle='#fffafbd9';g.lineWidth=2.1;g.stroke();
  g.restore();
}
class Expressions{
  constructor(img){
    this.image=img;
    this.canvas=document.createElement('canvas');this.canvas.width=W;this.canvas.height=H;
    this.ctx=this.canvas.getContext('2d',{willReadFrequently:true});
  }
  paint(p){
    const g=this.ctx;
    g.setTransform(1,0,0,1,0,0);g.clearRect(0,0,W,H);g.translate(-X,-Y);
    g.drawImage(this.image,X,Y,W,H,X,Y,W,H);
    const s=p.smile, reduce=.10*Math.max(0,s);
    eye(g,this.image,p.l*(1-reduce),p.gx,p.gy,s,false);
    eye(g,this.image,p.r*(1-reduce),p.gx,p.gy,s,true);
    lips(g,p.mouth,p.smile,p.width||0);
    return this.canvas;
  }
}
root.Express={Expressions,X,Y,W,H};
})(globalThis);
