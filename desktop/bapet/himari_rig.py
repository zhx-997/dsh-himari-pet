"""Himari 01: a small articulated relief mesh for the user's local artwork.

Source pixels are used as albedo. Model-space features and joint anchors are
specific to this one painting. This isn't a Cubism file or a full 3D head.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

import moderngl
import numpy as np
from PySide6.QtGui import QImage

from .face_pose import desk_pressure


DIGEST = "7a3d7d0a33a94bfb32d607d5a5cc51967066225afc628145d8c16e40b841bcd3"
DESK_DIGEST = "1753f27fb7901d0ea114ede4943cfed35ceea19e0feb3a0d82ce348567b05cec"
LEVEL = math.atan2(562-534, 664-501)


def matches(path, digest=DIGEST):
    try:
        with Path(path).open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() == digest
    except OSError:
        return False


VERTEX = """
#version 330
in vec2 pixel;
out vec2 uv;
uniform vec3 angles;
uniform float jaw, level;
mat2 rot(float a) {
    return mat2(cos(a),sin(a),-sin(a),cos(a));
}
// Author the neutral pose once in source coordinates. The whole hard visor
// uses the same rotation. No live controls are applied to this pass.
vec2 bindPosition(vec2 q) {
    vec2 base = vec2(605.,683.);
    float side = smoothstep(120.,375.,abs(q.x-600.));
    float neck = 1.-smoothstep(670.-side*85.,867.+side*55.,q.y);
    float halo = 1.-smoothstep(140.,365.,q.y);
    vec2 head = base + rot(level*neck*(1.-halo))*(q-base);
    vec2 center = vec2(595.,135.);
    return center + rot(-.027*halo)*(head-center);
}
void main(){
    uv = pixel;
    vec2 p = bindPosition(pixel);

    // The facial surface is inset between the fringe, sidelocks and chin.
    // The entire perimeter, headgear, ears, collar and rear hair stay in bind
    // pose. A constant screen-space silhouette also gives stable click-through.
    vec2 pivot = vec2(604.,550.);
    vec2 q = p - pivot;
    float sides = 1.-smoothstep(128.,211.,abs(q.x));
    float fringe = smoothstep(406.,520.,p.y);
    float neck = 1.-smoothstep(628.,731.,p.y);
    float skin = sides*fringe*neck;
    // Keep the visor completely outside the moving mesh, including its rims.
    skin *= smoothstep(345.,408.,pixel.x)*(1.-smoothstep(745.,785.,pixel.x));
    skin *= smoothstep(374.,458.,pixel.y);
    float depth = 0.;
    if (skin>0.) {
        // A compact facial cross-section, projected orthographically. The
        // bridge of the nose sits forward of the eyes. The jaw hinges below.
        vec2 radial = q/vec2(216.,236.);
        vec2 nasal = (q-vec2(-8.,63.))/vec2(37.,54.);
        depth = 143. - 60.*min(dot(radial,radial),1.) + 21.*exp(-dot(nasal,nasal));
        vec3 h = vec3(q,depth);
        h.xz = rot(-angles.x)*h.xz;
        h.yz = rot(-angles.y)*h.yz;
        h.xy = rot(angles.z)*h.xy;
        p += skin*(h.xy-q);
        float chin = smoothstep(643.,685.,p.y)*(1.-smoothstep(707.,731.,p.y))
                   * (1.-smoothstep(12.,75.,abs(q.x)));
        p.y += chin * 2.5 * jaw;
    }
    vec2 ndc = (p + vec2(42.,30.)) / vec2(1206.,1431.) * 2. - 1.;
    gl_Position = vec4(ndc, -depth*skin/1500., 1.);
}
"""

DESK_VERTEX = """
#version 330
in vec2 pixel;
out vec2 uv;
uniform vec3 angles;
uniform float jaw;
uniform vec4 press;
uniform float breath;
mat2 rot(float a) {
    return mat2(cos(a),sin(a),-sin(a),cos(a));
}
// Each fingertip rotates in the vertical/depth plane from its own knuckle.
// Weight is confined to the digit, tapering before the keycap's hard edge.
vec2 finger(vec2 p, vec2 joint, vec2 tip, float flex, float strength) {
    vec2 axis = tip-joint;
    float t = clamp(dot(p-joint,axis)/dot(axis,axis),0.,1.);
    float d = length(p-(joint+axis*t));
    float weight = smoothstep(.04,.84,t)*(1.-smoothstep(5.,16.,d));
    float angle = strength * flex * weight;
    vec2 arm = rot(angle) * vec2(21.*t, 33.*t);
    return vec2((arm.y-33.*t)*.34,21.*t-arm.x);
}
void main(){
    uv = pixel;
    vec2 p = pixel;
    float z = 0.;
    // Only model the exposed face below the rigid forehead display.
    vec2 r = pixel - vec2(790.,475.);
    float w = smoothstep(638.,704.,pixel.x)*(1.-smoothstep(891.,959.,pixel.x))
            * smoothstep(365.,451.,pixel.y)*(1.-smoothstep(548.,612.,pixel.y));
    if(w>0.) {
        vec2 local = r/vec2(183.,174.);
        vec2 nose = (r-vec2(-17.,45.))/vec2(35.,49.);
        z = 120. - 54.*min(dot(local,local),1.) + 23.*exp(-dot(nose,nose));
        vec3 head = vec3(r,z);
        head.xz = rot(-angles.x)*head.xz;
        head.yz = rot(-angles.y)*head.yz;
        head.xy = rot(angles.z)*head.xy;
        p += w*(head.xy-r);
        p.y += 2.1*jaw*smoothstep(559.,584.,pixel.y)*(1.-smoothstep(585.,609.,pixel.y))
               *(1.-smoothstep(21.,57.,abs(pixel.x-816.)));
    }
    // No displacement at the outer hair, halo, chair, monitor or desk.
    if (pixel.y>617. && pixel.y<942.) {
        vec2 v = (pixel-vec2(836.,774.))/vec2(205.,156.);
        p.y -= breath*(1.-smoothstep(.10,1.,length(v)));
    }
    if(pixel.y>944. && pixel.y<1071.){
        vec2 motion = vec2(0.);
        if(pixel.x>766. && pixel.x<966.) {
            motion += finger(pixel,vec2(855.,997.),vec2(807.,1048.),press.x,.134);
            motion += finger(pixel,vec2(888.,992.),vec2(836.,1055.),press.y,.129);
            motion += finger(pixel,vec2(919.,996.),vec2(862.,1056.),press.z,.113);
            motion *= 1.-smoothstep(1057.,1069.,pixel.y);
        }
        if(pixel.x>336. && pixel.x<448.)
            motion += finger(pixel,vec2(399.,990.),vec2(369.,1055.),press.w,.086);
        p += motion;
    }
    vec2 clip = p/vec2(1402.,1122.)*2.-1.;
    gl_Position = vec4(clip,-z*w/1500.,1.);
}
"""

FRAGMENT = """
#version 330
uniform sampler2D art;
uniform bool desk;
uniform vec2 gaze;
uniform vec4 press;
uniform vec2 eyes;
uniform float jaw, level;
in vec2 uv;
out vec4 color;
vec2 aligned(vec2 p){
    return mat2(cos(level),sin(level),-sin(level),cos(level))*p;
}
float cover(float d){
    float aa = max(.65, fwidth(d)*.58);
    return 1.-smoothstep(-aa,aa,d);
}
// Independent upper lids, curved lashes and translucent eyelid shadow.
// Positive x is outward on both eyes. At rest keep the original artwork.
vec3 lid(vec3 src, vec2 q, float openEye){
    if(openEye>.998 || q.x < -65. || q.x > 102. || abs(q.y)>37.) return src;
    float t = clamp(1.-openEye,0.,1.);
    float x = q.x;
    float f = clamp((x+60.)/154., 0., 1.);
    float u = clamp((x-3.)/62.,-1.,1.);
    float arch = 1.-u*u;
    float top = -12.5 - .133*x - 8.7*arch;
    float bottom = 3. + 15.*arch;
    float wing = smoothstep(48.,97.,x);
    top = mix(top, -17., wing);
    bottom = mix(bottom, -17., wing);
    float hi = smoothstep(-64.,-47.,x)*(1.-smoothstep(76.,99.,x));
    float end = mix(5. + 8.*arch - .055*x, -15.,wing);
    float line = mix(top + 5., end, smoothstep(.0,1.,t));
    float a = cover(max(max(top-2.4-q.y,q.y-bottom-3.),max(-61.-x,x-97.)));
    // Keep the highlighted fringe and cheek hair above and outside the lids.
    float hairLight = smoothstep(.49,.72,src.r)*smoothstep(-.052,.02,src.b-src.r);
    a *= 1.-hairLight*(1.-smoothstep(-16.,-11.,q.y));
    vec3 skin = mix(vec3(.992,.895,.886),vec3(.974,.776,.789),smoothstep(-39.,69.,x));
    skin += .025 * smoothstep(-17.,13.,q.y);
    skin -= vec3(.060,.092,.085)*exp(-.021*(q.y-line+6.)*(q.y-line+6.));
    float raised = 1.-smoothstep(line+1., line+3., q.y);
    float mask = max(raised, smoothstep(.64,.99,t)) * smoothstep(0.,.21,t);
    vec3 base = mix(src,skin, a*mask*hi);
    float thick = (.55+4.2*pow(max(0.,sin(3.14159*f)),.9))*mix(1.,.70,t);
    float lash = cover(abs(q.y-line)-thick)*smoothstep(0.,.27,t)
               * smoothstep(-61.,-47.,x)*(1.-smoothstep(78.,94.,x));
    float tip = cover(abs(q.y-line + max(0.,x-38.)*.37)-1.55)
                *smoothstep(32.,44.,x)*(1.-smoothstep(48.,57.,x));
    return mix(base,vec3(.231,.165,.237),max(tip*t,lash));
}
vec3 lips(vec3 src, vec2 p){
    if(jaw<.005 || abs(p.x)>37. || abs(p.y)>40.) return src;
    float x = p.x/(26.+3.*jaw);
    float arc = max(0., 1.-x*x);
    float smile = 3.*arc-1.;
    float upper = smile-6.*jaw*arc;
    float lower = smile+24.*jaw*pow(arc,.73);
    float d = max(max(upper-p.y,p.y-lower),abs(p.x)-26.-3.*jaw);
    vec3 inside = mix(vec3(.34,.135,.196),vec3(.60,.226,.29),smoothstep(0.,22.,p.y));
    float tongue = cover(13.*jaw+7.*x*x-p.y);
    inside = mix(inside,vec3(.945,.508,.54),tongue);
    float tooth = cover(p.y-upper-3.3*jaw*arc) * smoothstep(.21,.59,jaw);
    inside = mix(inside,vec3(.997,.95,.953),tooth);
    vec3 edge = mix(src,vec3(.477,.222,.245),cover(d-.95));
    return mix(src,mix(edge,inside,cover(d+.6)),smoothstep(0.,.16,jaw));
}
void main(){
    if(desk) {
        vec2 a = aligned(uv-vec2(728.,485.));
        vec2 b = aligned(uv-vec2(852.,461.));
        vec2 ia = (a-vec2(-2.,0.))/vec2(24.,12.);
        vec2 ib = (b-vec2(1.,0.))/vec2(27.,14.);
        float iris = 1.-smoothstep(.48,1.10,min(length(ia),length(ib)));
        color = texture(art,(uv-gaze*iris)/vec2(1402.,1122.));
        if (color.a<.003) discard;
        color.rgb = lid(color.rgb,vec2((-a.x-10.)*1.36,a.y*1.22),eyes.x);
        color.rgb = lid(color.rgb,vec2((b.x-6.)*1.2,b.y*1.15),eyes.y);
        color.rgb = lips(color.rgb,aligned(uv-vec2(810.,560.))*1.31);
        // Light settles on the front bevel of the active key, not the hand.
        vec3 distanceX = (vec3(uv.x)-vec3(805.,836.,866.))/12.;
        float lit = dot(exp(-distanceX*distanceX),press.xyz)
                  * exp(-pow(abs(uv.y-1075.)/5.,2.));
        color.rgb += vec3(.012,.103,.137)*lit*color.a;
        return;
    }
    color = texture(art,uv/vec2(1122.,1402.));
    if(color.a<.003) discard;
    if(uv.y>460. && uv.y<625. && uv.x>365. && uv.x<786.){
        vec2 a = aligned(uv-vec2(501.,562.));
        vec2 b = aligned(uv-vec2(664.,534.));
        color.rgb = lid(color.rgb,vec2(-a.x-15.,a.y),eyes.x);
        color.rgb = lid(color.rgb,b,eyes.y);
    }
    color.rgb = lips(color.rgb,aligned(uv-vec2(597.,655.)));
}
"""


class HimariRig:
    def __init__(self, ctx, image):
        self.ctx = ctx
        self.desk = image.size().toTuple() == (1402,1122)
        self.canvas = (1402,1122) if self.desk else (1206,1431)
        self.program = ctx.program(vertex_shader=DESK_VERTEX if self.desk else VERTEX,
                                   fragment_shader=FRAGMENT)
        self.program["level"] = math.atan2(24.,124.) if self.desk else LEVEL
        self.program["desk"] = self.desk
        rgba = image.convertToFormat(QImage.Format.Format_RGBA8888_Premultiplied)
        self.art = ctx.texture(image.size().toTuple(), 4, rgba.constBits())
        self.art.build_mipmaps()
        self.art.repeat_x = self.art.repeat_y = False
        # Extra topology only at the fingers to preserve narrow gaps between keys.
        if self.desk:
            x = np.unique(np.r_[np.linspace(0,1402,164), 330:423:3, 785:926:3])
            y = np.unique(np.r_[np.linspace(0,1122,134), 980:1071:3])
        else:
            x, y = np.linspace(0,1122,119), np.linspace(0,1402,151)
        xx, yy = np.meshgrid(x, y)
        self.vertices = ctx.buffer(np.dstack((xx,yy)).astype("f4"))
        first = np.arange(xx.size).reshape(xx.shape)[:-1, :-1, None]
        w = xx.shape[1]
        self.indices = ctx.buffer((first + [0,1,w,w,1,w+1]).astype("u4"))
        self.mesh = ctx.vertex_array(self.program, [(self.vertices,"2f","pixel")], self.indices)
        self.target = None

    def draw(self, size, values, offset=(0.,0.), t=0., dt=0.):
        ctx = self.ctx
        if self.target is None or self.target.size != size:
            if self.target is not None:
                self._free_target()
            self.surface = ctx.renderbuffer(size, components=4)
            self.depth = ctx.depth_renderbuffer(size)
            self.target = ctx.framebuffer([self.surface], self.depth)
        self.target.use()
        ctx.viewport = (0,0,*size)
        ctx.enable_only(moderngl.DEPTH_TEST)
        ctx.depth_mask = True
        self.target.clear(0.,0.,0.,0.,depth=1.)
        self.art.use(0)
        yaw, pitch, roll, left, right, jaw = map(float,values)
        # A single projection budget for position + rotation prevents a turn
        # and a sideways translation from doubling the apparent travel.
        ax = (yaw + .115*float(offset[0])) * .46
        ay = (pitch + .092*float(offset[1])) * .44
        self.program["angles"].value = (.115*math.tanh(ax/.115),
                                        .070*math.tanh(ay/.070),
                                        .050*math.tanh(roll*6.))
        self.program["eyes"].value = left, right
        self.program["press"].value = desk_pressure(t) if self.desk else (0.,0.,0.,0.)
        self.program["gaze"].value = (2.9*math.tanh(ax*11.), 1.85*math.tanh(ay*14.))
        if self.desk:
            self.program["breath"].value = 1.5*math.sin(1.47*t)
        self.program["jaw"].value = jaw
        self.mesh.render()
        raw = self.target.read(components=4,alignment=4)
        return QImage(raw, *size, size[0]*4, QImage.Format.Format_RGBA8888_Premultiplied).copy()

    def _free_target(self):
        for obj in (self.target, self.surface, self.depth):
            obj.release()
        self.target = None

    def close(self):
        if self.target is not None:
            self._free_target()
        for obj in (self.mesh, self.indices, self.vertices, self.art, self.program):
            obj.release()
