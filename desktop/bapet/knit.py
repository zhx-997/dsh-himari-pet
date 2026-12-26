"""Procedural knitted throw for the desktop model, rendered in the chair's frame."""
import numpy as np

VERTEX = """
#version 330 core
in vec2 grid;
uniform mat4 clip_from_model;
uniform float lift;
uniform vec2 kicks;
out vec2 uv;
out vec3 surface;
out float pleat;
void main() {
    float u = grid.x, v = grid.y, a = abs(u);
    float edge = smoothstep(.48,1.,a);
    float top = .411 + .226*lift - .039*edge + lift*(.005*sin(u*5.2)-.002*cos(u*7.));
    float bottom = .197 + .055*lift - .021*edge + .007*sin(8.*u+.35);
    // A curved front hanging over the knees, with a doubled upper cuff.
    float tuck = exp(-pow(abs(a-.47)*5.,2.)) * lift;
    float w = .155 + .016*sin(3.14*v) + .003*v - .004*lift*(1.-v);
    float x = u*w;
    float y = mix(top,bottom,v) + (.021-.017*lift)*sin(6.283*v)
              - edge*.031*sin(3.14*v) + .005*tuck*(1.-v);
    float z = mix(mix(.14,.338,1.-pow(1.-v,2.9)),mix(.15,.331,smoothstep(.096,.84,v)),lift)
              - edge*(.052+.052*sin(3.14*v)) - a*a*.014;
    // Gather below the hands. The folds travel towards the centre as the hem rises.
    float phi = (u+.032*sin(5.*v+u*2.)) * (14.5+lift*(1.-v)*3.);
    pleat = .68*cos(phi)+.32*sin(1.8*phi+1.1);
    z += (.008+.004*lift)*pleat + .005*sin(3.14*v) - .006*tuck;
    float roll = sin(3.14159*clamp(v/.175,0.,1.));
    z += roll*.013;
    y += roll*.003*(1.-lift);
    float fluff = cos(31.416*u);
    y += (.003*fluff+.002*cos(64.*u))*(1.-smoothstep(.0,.065,v));
    z += .0018*fluff*roll;
    // Let the bottom of the throw ride up over the moving toes.
    float left = 1.-smoothstep(.28,.85,abs(u-.32));
    float right = 1.-smoothstep(.28,.85,abs(u+.32));
    float kick = max(left*kicks.x, right*kicks.y);
    z += .066*kick*smoothstep(.33,1.,v);
    y += .075*kick*smoothstep(.42,1.,v);
    uv = grid;
    surface = vec3(x,y,z);
    gl_Position = clip_from_model * vec4(surface,1.);
}
"""

FRAGMENT = """
#version 330 core
in vec2 uv;
in vec3 surface;
in float pleat;
uniform float lift;
uniform float outline;
out vec4 color;
float ink(float field, float radius) {
    float aa = max(.0005, .52*fwidth(field));
    return 1.-smoothstep(radius-aa,radius+aa,field);
}
float petal(vec2 p) {
    p.y = abs(p.y);
    return abs(p.x)*1.65 + abs(p.y-.54);
}
float flower(vec2 p) {
    vec2 q = mat2(.5,.866,-.866,.5)*p;
    float petals = min(petal(p), min(petal(q),petal(mat2(.5,.866,-.866,.5)*q)));
    return max(ink(petals,.395),ink(length(p),.17));
}
void main() {
    float a = abs(uv.x), v = uv.y;
    float border = .176+.008*cos(31.416*uv.x);
    float seam = min((1.-a)*.54,1.-v);
    vec3 shadow = vec3(.226,.217,.376);
    vec3 milk = vec3(1.,.969,.941);
    vec3 ice = vec3(.66,.888,1.);
    vec3 yarn = mix(vec3(.653,.648,.902),vec3(.398,.396,.697),smoothstep(.27,.91,v));
    // Tonal diamond twill, a knitted snow flower and the two little stars.
    vec2 p = vec2(uv.x*1.7, (v-.53)*3.6);
    vec2 twill = abs(fract(vec2(p.x+p.y,p.x-p.y))-.5);
    yarn += vec3(.055)*ink(min(twill.x,twill.y),.062);
    float band = abs(v-.835);
    yarn = mix(yarn,shadow,.62*ink(band,.069));
    yarn = mix(yarn,ice,.95*ink(abs(band-.053),.009));
    float lozenge = abs(fract(uv.x*5.+.5)-.5)+band*7.;
    yarn = mix(yarn,milk,ink(lozenge,.24));
    float emblem = flower(vec2(uv.x*2.82,(v-.52)*(4.90+1.1*lift)));
    vec2 star = vec2((a-.566)*5.,(v-.50)*5.1);
    float gleam = abs(star.x) + abs(star.y)*.66;
    yarn = mix(yarn,ice, ink(gleam,.38));
    yarn = mix(yarn,milk, max(emblem,ink(gleam,.215)));
    yarn = mix(yarn,shadow,.48*ink(abs(v-border-.009),.022));
    yarn = mix(yarn,ice,ink(abs(v-border-.061),.012));
    yarn = mix(yarn,vec3(.8,.789,.96),ink(seam,.041));
    yarn = mix(yarn,milk,ink(seam,.023));
    // Plush sherpa lining with a scalloped inner edge.
    vec3 cuff = mix(milk,vec3(.815,.777,.932),smoothstep(.088,.18,v));
    cuff += .022*cos(31.416*uv.x);
    yarn = mix(yarn,cuff,ink(v-border,0.));
    vec3 n = normalize(cross(dFdx(surface),dFdy(surface)));
    if (n.z < 0.) n = -n;
    float light = dot(n,normalize(vec3(-.36,.72,.72)));
    float tone = .84 + .16*smoothstep(-.36,.65,light) + .062*pleat - .105*a*a;
    tone -= .10*(1.-lift)*smoothstep(.28,.41,v)*(1.-smoothstep(.41,.61,v));
    yarn *= tone;
    float rim = min(seam,v);
    float stroke = max(.003,outline*fwidth(rim));
    color = vec4(mix(yarn, vec3(.087,.078,.149), ink(rim,stroke)),1.);
}
"""


class KnitMesh:
    """A single draw call with fixed topology. No new textures or per-frame uploads."""
    def __init__(self, ctx):
        self.program = ctx.program(vertex_shader=VERTEX, fragment_shader=FRAGMENT)
        u, v = np.meshgrid(np.linspace(-1, 1, 73), np.linspace(0, 1, 41))
        columns = u.shape[1]
        base = np.arange(u.size).reshape(u.shape)[:-1, :-1, None]
        self.vertices = ctx.buffer(np.stack((u, v), axis=-1).astype('f4'))
        self.indices = ctx.buffer((base + [0, columns, 1, 1, columns, columns+1]).astype('u4'))
        self.vao = ctx.vertex_array(self.program, [(self.vertices, '2f', 'grid')], self.indices)

    def draw(self, transform, cloth, outline):
        self.program['clip_from_model'].write(transform)
        self.program['lift'].value = cloth[0]
        self.program['kicks'].value = cloth[1:]
        self.program['outline'].value = outline
        self.vao.render()

    def release(self):
        for obj in (self.vao, self.indices, self.vertices, self.program):
            obj.release()
