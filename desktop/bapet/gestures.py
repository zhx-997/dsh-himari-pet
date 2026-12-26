"""Skeletal gestures layered over the desktop model's seated animation."""
from __future__ import annotations

import math
import random
import numpy as np


def _ease(x):
    t = min(1., max(0., x))
    return t * t * (3. - 2. * t)


GESTURES = {
    'tuck': ('裹紧小毯子', 5.8),
    'wave': ('挥手打招呼', 3.35),
    'peek': ('好奇地歪头', 3.8),
    'think': ('托腮思考', 5.6),
    'feet': ('晃晃小脚', 4.8),
    'doze': ('打个盹', 7.4),
    'giggle': ('掩嘴轻笑', 4.15),
    'glance': ('扶着轮椅回望', 4.65),
    'idea': ('灵光一闪', 3.95),
    'warm': ('搓手取暖', 5.4),
    'stretch': ('舒展双臂', 5.8),
    'hide': ('裹着毯子偷看', 6.6),
}

SOURCES = {'giggle': 'Cafe_Reaction', 'glance': 'Cafe_Walk', 'idea': 'Exs_Cutin_04'}

CLIP_GROUPS = {
    '咖啡厅与编队': {
        'Cafe_Reaction': '互动', 'Cafe_Idle': '坐姿待机', 'Cafe_Walk': '移动',
        'Formation_Idle': '编队待机', 'Formation_Pickup': '编队选中',
    },
    '特写与出场': {
        **{f'Exs_Cutin_{i:02}': f'特写 {i}' for i in range(1, 5)},
        'Tactical_Start': '开场',
    },
    '姿势记录': {
        'Recorded': '姿势 1', **{f'Recorded_{i}': f'姿势 {i+1}' for i in range(1, 6)},
    },
    '场景动作': {f'SM033201_{name}': label for name, label in (
        ('Appearance', '登场'), ('Move_End_Normal', '停下'), ('Move_Ing', '移动中'),
        ('Normal_Attack_Delay', '动作停顿'), ('Normal_Attack_End', '动作收尾'),
        ('Normal_Attack_Ing', '动作进行中'), ('Normal_Attack_Start', '动作起手'),
        ('Normal_Idle', '待机'), ('Normal_Reload', '准备'), ('Public', '通用动作'),
        ('Vital_Destroy', '倒下'), ('Vital_Panic', '慌张'), ('Vital_Retreat', '离场'),
    )},
}


def _pulse(t, start, peak, hold, end):
    """Smooth attack and release with an optional plateau."""
    return _ease((t-start)/(peak-start)) * (1. - _ease((t-hold)/(end-hold)))


def envelope(t):
    """Gather, lift, give the hem a smaller tug, settle and let go."""
    def ramp(start, end):
        return _ease((t - start) / (end - start))

    height = (.88 * ramp(.22, 1.55) + .12 * ramp(1.62, 2.06)
              - .055 * ramp(2.06, 2.58)) * (1. - ramp(3.92, 5.62))
    snuggle = ramp(1.13, 2.3) - ramp(3.56, 4.94)
    blink = ramp(1.82, 2.12) - ramp(3.37, 3.82)
    return height, snuggle, blink


def _aim(a, b):
    """Shortest rotation between two limb segments."""
    x, y, z = np.cross(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))
    k = np.array([[0., -z, y], [z, 0., -x], [-y, x, 0.]])
    cos = a @ b / (np.linalg.norm(a) * np.linalg.norm(b))
    return np.eye(3) + k + k @ k / max(.0001, 1. + cos)


def _rotate(x, z):
    c, s, a, b = math.cos(x), math.sin(x), math.cos(z), math.sin(z)
    return np.array([[a, -b*c, b*s], [b, a*c, -a*s], [0., s, c]])


def _move(world, indices, pivot, destination, rotation):
    part = world[indices]
    part[:, :3, 3] -= pivot
    part[:, :3] = rotation @ part[:, :3]
    part[:, :3, 3] += destination
    world[indices] = part


def _yaw(angle):
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[c, 0., s], [0., 1., 0.], [-s, 0., c]])


class SeatedGestures:
    """One instance per pet. Only the matching seated rig uses this layer."""

    @classmethod
    def for_model(cls, model, idle):
        # This accessory is fitted in metres to the local CH0332 mesh.
        if idle is None or model.animations[idle].name != 'Cafe_Idle':
            return None
        if not any(m.name == 'CH0332_Wheelchair_Mesh' for m in model.meshes):
            return None
        indices = {n.name: i for i, n in enumerate(model.nodes)}
        try:
            return cls(model, indices, idle)
        except (KeyError, np.linalg.LinAlgError):
            return None

    def __init__(self, model, indices, idle):
        def branch(root):
            nodes = [root]
            for i in nodes:
                nodes.extend(model.nodes[i].children)
            return nodes

        self.head = indices['Bip001 Head']
        self.head_nodes = branch(self.head)
        self.eyes = [i for i in self.head_nodes if 'eye' in model.nodes[i].name.lower()]
        # Use the avatar's own closed lids in head space. Do not drive the mouth.
        closed, _ = model.bake(idle).sample(7.47)
        self.lids = np.linalg.inv(closed[self.head]) @ closed[self.eyes]
        self.arms = []
        self.legs = []
        self.index_fingers = []
        for side, sign in [('L', 1), ('R', -1)]:
            self.index_fingers.append(indices[f'Bip001 {side} Finger11'])
            calf = indices[f'Bip001 {side} Calf']
            foot = indices[f'Bip001 {side} Foot']
            self.legs.append((calf, foot, branch(calf), branch(foot)))
            arm, fore, hand, twist, wrist = (
                indices[f'Bip001 {side} UpperArm'], indices[f'Bip001 {side} Forearm'],
                indices[f'Bip001 {side} Hand'], indices[f'Bip001 {side}UpArmTwist'],
                indices[f'Bip001 {side} ForeTwist'])
            forearm, fingers = branch(fore), branch(hand)
            upper = [i for i in branch(arm) if i not in forearm and i != wrist] + [twist]
            lower = [i for i in forearm if i not in fingers] + [wrist]
            self.arms.append((sign, arm, fore, hand, upper, lower, fingers))
        # 只取所需的手和头部轨迹，保留当前坐姿和轮椅位置。
        names = model.animation_names
        self.clips = {key: model.bake(names.index(name))
                      for key, name in SOURCES.items() if name in names}
        self.actions = tuple(key for key in GESTURES if key not in SOURCES or key in self.clips)
        self.delay = random.uniform(3., 5.)
        self.action = None
        self.elapsed = 0.
        self.release = (0., 0., 0.)
        self.side = 1
        self._bag = []
        self._last = None
        self._hover = 0.
        self._answered = False
        self._cooldown = 0.

    @property
    def active(self):
        return self.action is not None

    def _choose(self):
        # Each round contains every gesture. Avoid repeating across rounds.
        if not self._bag:
            self._bag = list(self.actions)
            random.shuffle(self._bag)
        if self._bag[-1] == self._last and len(self._bag) > 1:
            self._bag[-1], self._bag[0] = self._bag[0], self._bag[-1]
        return self._bag.pop()

    def begin(self, action, side=None):
        if action not in self.actions:
            raise ValueError(action)
        self.action = self._last = action
        if action in self._bag:
            self._bag.remove(action)
        self.elapsed = 0.
        self.delay = random.uniform(7., 15.)
        self.side = side or random.choice((-1, 1))
        if action == 'peek':
            self._cooldown = 22.
        self._hover = 0.

    def interrupt(self):
        if self.active:
            self.release = self._cloth()
        self.action = None

    def advance(self, dt, *, can_start, hover_side=0):
        self._cooldown = max(0., self._cooldown - dt)
        if not hover_side:
            self._answered = False
        if not can_start or not hover_side or self.active:
            self._hover = 0.
        if self.active:
            self.elapsed += dt
            if self.elapsed >= GESTURES[self.action][1]:
                self.action = None
            return
        if not can_start:
            return
        if hover_side and not self._answered:
            self._hover += dt
            if self._hover >= .65:
                self._answered = True
                if self._cooldown == 0.:
                    self.begin('peek', hover_side)
                    return
        self.delay -= dt
        if self.delay <= 0.:
            self.begin(self._choose())

    def _look(self, out, pitch, tilt, turn=0., blink=0., dip=0.):
        if blink:
            eyes = out[self.head] @ self.lids
            out[self.eyes] += (eyes - out[self.eyes]) * blink
        pivot = out[self.head, :3, 3].copy()
        _move(out, self.head_nodes, pivot, pivot + [0., -dip, .8*dip],
              _yaw(turn) @ _rotate(pitch, tilt))

    @staticmethod
    def _reach(out, arm_data, goal, u, rotation, arc=.032):
        sign, arm, fore, hand, upper, lower, fingers = arm_data
        shoulder, elbow, palm = out[[arm, fore, hand], :3, 3]
        target = palm + (np.asarray(goal) - palm)*u
        target += np.array([sign*.035, 0., arc]) * (4.*u*(1.-u))
        # Two-bone IK. The elbow stays out to the side and below the wrist.
        a, b = np.linalg.norm(elbow-shoulder), np.linalg.norm(palm-elbow)
        axis = target - shoulder
        length = np.linalg.norm(axis)
        axis /= max(length, .0001)
        length = np.clip(length, abs(a-b)+.0001, a+b-.0001)
        target = shoulder + axis*length
        mid = (a*a - b*b + length*length) / (2.*length)
        bend = elbow - shoulder + np.array([sign*.055, -.043, 0.])*u
        bend -= axis * (bend @ axis)
        direction = bend / max(.0001, np.linalg.norm(bend))
        joint = shoulder + axis*mid + direction*math.sqrt(max(0., a*a-mid*mid))
        _move(out, upper, shoulder, shoulder, _aim(elbow-shoulder, joint-shoulder))
        _move(out, lower, elbow, joint, _aim(palm-elbow, target-joint))
        _move(out, fingers, palm, target, rotation)

    def _tuck(self, out, t):
        _, snuggle, blink = envelope(t)
        self._look(out, .11*snuggle, -.095*snuggle, blink=blink, dip=.009*snuggle)
        for arm in self.arms:
            sign = arm[0]
            u = envelope(t - (.085 if sign < 0 else 0.))[0]
            if u > 0.:
                goal = [sign * (.104 - .015*snuggle), .569 + sign*.006, .193]
                self._reach(out, arm, goal, u, _rotate(-.2*u, (-.20 if sign > 0 else .49)*u))

    def _wave(self, out, t):
        lift = _pulse(t, .12, .87, 2.33, 3.22)
        swing = _pulse(t, .65, 1., 2.11, 2.6) * math.sin(8.9*(t-.87))
        nod = _pulse(t, .63, .95, 1., 1.38)
        lean = _pulse(t, .28, .92, 2.32, 3.12)
        self._look(out, -.065*lean + .09*nod, .12*lean, -.06*lean,
                   blink=_pulse(t, .83, .94, 1.11, 1.26))
        goal = [.177 - .026*swing, .628 + .008*swing, .148]
        rotation = _rotate(0., -1.58*lift + .43*swing) @ _yaw(-.63*lift)
        self._reach(out, self.arms[0], goal, lift, rotation, arc=.052)

    def _peek(self, out, t):
        turn = _pulse(t, .04, .58, 2.54, 3.49)
        tilt = _pulse(t, .32, 1.05, 2.27, 3.38)
        second = _pulse(t, 1.48, 1.81, 1.94, 2.54)
        self._look(out, -.095*tilt + .06*second, -self.side*(.21*tilt + .065*second),
                   self.side*.31*turn, blink=_pulse(t, 1.26, 1.36, 1.42, 1.56))

    def _think(self, out, t):
        hand = _pulse(t, .08, 1.04, 4.43, 5.46)
        tilt = _pulse(t, .55, 1.4, 3.97, 5.16)
        glance = _pulse(t, 1.6, 2.35, 3.33, 4.08)
        nod = _pulse(t, 3.69, 3.96, 4.04, 4.46)
        self._look(out, .06*tilt - .155*glance + .09*nod, -.116*tilt,
                   -.215*glance, blink=_pulse(t, 3.65, 3.86, 4.08, 4.31), dip=.006*tilt)
        goal = [.062, .603 + .014*glance - .006*nod, .13]
        self._reach(out, self.arms[0], goal, hand, _rotate(0., -.81*hand) @ _yaw(-.61*hand))

    def _point_hand(self, out, side, goal, direction, u, arc=.038):
        """Turn the fingers with the wrist while the elbow follows the new path."""
        arm = self.arms[side]
        start = out[self.index_fingers[side], :3, 3] - out[arm[3], :3, 3]
        end = np.asarray(direction) * (np.linalg.norm(start) / np.linalg.norm(direction))
        self._reach(out, arm, goal, u, _aim(start, start + u*(end-start)), arc)

    def _giggle(self, out, t):
        hand = _pulse(t, .08, 1.09, 2.95, 4.05)
        smile = _pulse(t, .65, 1.28, 2.42, 3.28)
        bob = _pulse(t, 1.18, 1.42, 1.45, 1.74) + .68*_pulse(t, 1.71, 1.94, 1.98, 2.34)
        # 咖啡厅互动的后半段。把手跟随头部的偏移带到当前坐姿。
        src, _ = self.clips['giggle'].sample(7.18 + .68*t, loop=False)
        self._look(out, .055*smile + .085*bob, -.107*smile, -.08*smile,
                   blink=_pulse(t, 1.02, 1.26, 2.14, 2.52), dip=.009*bob)
        wrist = self.arms[0][3]
        goal = out[self.head, :3, 3] + src[wrist, :3, 3] - src[self.head, :3, 3]
        goal += [-.01, -.008, .015]
        self._point_hand(out, 0, goal, src[self.index_fingers[0], :3, 3] - src[wrist, :3, 3], hand)

    def _glance(self, out, t):
        brace = _pulse(t, .08, 1.04, 3.53, 4.52)
        turn = _pulse(t, .52, 1.56, 2.91, 3.97)
        tip = _pulse(t, 1.46, 1.93, 2.48, 3.04)
        self._look(out, -.065*turn - .095*tip, .11*tip, .54*turn,
                   blink=_pulse(t, .78, .89, .97, 1.14) + _pulse(t, 3., 3.14, 3.2, 3.4))
        src, _ = self.clips['glance'].sample(t)
        goal = src[self.arms[0][3], :3, 3]
        self._point_hand(out, 0, goal, src[self.index_fingers[0], :3, 3] - goal, brace)

    def _idea(self, out, t):
        pause = _pulse(t, .06, .46, .52, .91)
        lift = _pulse(t, .24, 1.55, 2.63, 3.88)
        nod = _pulse(t, 2.13, 2.45, 2.51, 2.93)
        self._look(out, .105*pause - .14*lift + .155*nod, .09*lift, -.12*lift,
                   blink=pause, dip=.006*nod)
        # 特写有镜头位移。以头部为原点，抬手时让指尖朝上。
        src, _ = self.clips['idea'].sample(.77*t, loop=False)
        wrist = self.arms[1][3]
        offset = src[wrist, :3, 3] - src[self.head, :3, 3]
        goal = out[self.head, :3, 3] + offset * [.92, .95, .48] + [-.012, -.018, .117]
        direction = src[self.index_fingers[1], :3, 3] - src[wrist, :3, 3]
        self._point_hand(out, 1, goal, direction * [.35, 1., .4], lift, .075)

    def _warm(self, out, t):
        huddle = _pulse(t, .56, 1.54, 3.83, 4.89)
        rub = _pulse(t, 1.15, 1.53, 3.14, 3.82) * math.sin(10.2*(t-1.15))
        breath = _pulse(t, 3.1, 3.8, 4.02, 4.69)
        self._look(out, .18*huddle, .045*huddle, blink=breath, dip=.009*breath)
        for i, arm in enumerate(self.arms):
            sign = arm[0]
            lift = _pulse(t - .13*i, .08, 1.16, 4.19, 5.18)
            goal = [sign*.033, .528 + .017*sign*rub + .045*breath, .188 + .007*sign*rub]
            self._point_hand(out, i, goal, [-sign*.23, 1., .24], lift)

    def _stretch(self, out, t):
        lean = _pulse(t, .58, 1.94, 3.35, 4.99)
        sigh = _pulse(t, 3.29, 4.38, 4.42, 5.49)
        self._look(out, -.177*lean + .097*sigh, self.side*.065*lean,
                   blink=_pulse(t, 1.05, 1.75, 3.25, 4.09))
        for i, arm in enumerate(self.arms):
            sign = arm[0]
            lift = _pulse(t - .16*i, .06, 1.86, 3.18, 5.41)
            up = _pulse(t, 1.41, 2.36, 2.59, 3.91)
            goal = [sign*(.235 - .027*up), .573 + .133*up, .135 + .055*sigh]
            self._point_hand(out, i, goal, [sign*.32, 1., .32], lift, .072)

    @staticmethod
    def _cover(t):
        return _pulse(t, .08, 1.43, 4.81, 6.44)

    def _hide(self, out, t):
        tuck = self._cover(t)
        peek = _pulse(t, 1.97, 2.84, 3.74, 4.65)
        self._look(out, .215*tuck - .26*peek, -self.side*.15*peek, self.side*.29*peek,
                   blink=_pulse(t, .81, 1.31, 2., 2.37), dip=.018*tuck - .014*peek)
        for arm in self.arms:
            sign = arm[0]
            goal = [sign*.092, .587 - .013*peek, .193]
            self._reach(out, arm, goal, tuck, _rotate(-.2*tuck, (-.2 if sign > 0 else .49)*tuck))

    def _doze(self, out, t):
        sleep = _pulse(t, .55, 2.15, 5.31, 5.94)
        bob = _pulse(t, 1.44, 2.17, 2.3, 3.) + _pulse(t, 4., 5.27, 5.4, 5.81)
        wake = _pulse(t, 5.57, 6.02, 6.1, 6.92)
        blink = _pulse(t, .3, 1.32, 5.55, 5.84) + _pulse(t, 6.29, 6.39, 6.47, 6.61)
        self._look(out, .18*sleep + .102*bob - .104*wake, self.side*.137*sleep,
                   blink=blink, dip=.013*sleep + .006*bob - .006*wake)

    @staticmethod
    def _kick(t):
        return (_pulse(t, .42, .88, .94, 1.64)
                + .72*_pulse(t, 1.96, 2.41, 2.47, 3.19))

    def _feet(self, out, t):
        down = _pulse(t, .15, .81, 3.32, 4.44)
        self._look(out, .122*down, .054*math.sin(3.8*t)*down)
        for i, (calf, foot, leg, toes) in enumerate(self.legs):
            kick = self._kick(t - i*.72)
            knee = out[calf, :3, 3].copy()
            _move(out, leg, knee, knee, _rotate(-.44*kick, 0.))
            ankle = out[foot, :3, 3].copy()
            _move(out, toes, ankle, ankle, _rotate(.14*kick, 0.))

    def _cloth(self):
        # Height of the cuff and displacement over each foot respectively.
        if self.action == 'tuck':
            return envelope(self.elapsed)[0], 0., 0.
        if self.action == 'hide':
            return self._cover(self.elapsed), 0., 0.
        if self.action == 'feet':
            return 0., self._kick(self.elapsed), self._kick(self.elapsed - .72)
        return 0., 0., 0.

    def pose(self, world, fade):
        cloth = self._cloth()
        if fade < 1.:
            weight = 1. - _ease(fade)
            cloth = tuple(max(a, b*weight) for a, b in zip(cloth, self.release))
        else:
            self.release = (0., 0., 0.)
        if not self.active:
            return world, cloth
        # The baked pose may also feed live capture. Never edit it in place.
        out = world.copy()
        getattr(self, '_' + self.action)(out, self.elapsed)
        return out, cloth
