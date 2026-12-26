const assert = require('node:assert/strict');
const {test} = require('node:test');
require('../../HimariLive/assets/motion.js');

test('待机眨眼完整闭合，面捕和演示保留原有眼睛开合', () => {
  const body = new Motion.Posture();
  let closed = 0, previous = 1;
  for (let i=0; i<900; i++) {
    const p = Motion.rest();
    body.apply(p,i/30,1/30,'idle',null);
    assert.equal(p.l,p.r);
    if (previous>0 && p.l===0) closed++;
    previous=p.l;
  }
  assert.ok(closed>=4);
  for (const mode of ['live','test']) {
    for (let i=0; i<300; i++) {
      const p = Motion.rehearsal(i/30);
      const {l,r,pitch,roll} = p;
      body.apply(p,30+i/30,1/30,mode,null);
      assert.deepEqual([p.l,p.r,p.pitch,p.roll],[l,r,pitch,roll]);
    }
  }
});

test('持续敲击才前倾，托腮遇到键盘输入时平滑收手', () => {
  const body=new Motion.Posture();
  let p, beat=0;
  for (let i=0; i<=50*30; i++) {
    const mouse=i<48*30;
    if (!mouse && i%5===0) beat++;
    const last=p;
    p=Motion.rest();
    body.apply(p,i/30,1/30,'idle',[0,0,beat,mouse?2:1,0,mouse]);
    if (last) assert.ok(Math.abs(last.chin-p.chin)<.065);
    if (i===11*30||i===47*30) assert.ok(p.chin>.98);
    if (i===26*30) assert.ok(p.chin<.001);
    if (i===48*30) assert.equal(p.focus,0);
  }
  assert.ok(p.chin<.001 && p.focus>.9);
});

test('无键鼠事件时手的位置不变，空闲动作只在关闭面捕后接管头部', () => {
  for (const mode of ['live','idle']) {
    const body=new Motion.Posture();
    const mouse=[0,0,0,0,0,true];
    let p;
    for (let i=0; i<=128*30; i++) {
      p=Motion.rest();
      body.apply(p,i/30,1/30,mode,mouse);
      assert.equal(mouse[5],true);
      if (i===7*30) assert.ok(p.relax>.99);
      if (i===27*30||i===99*30) assert.equal(p.stretch>.95,mode==='idle');
      if (i===53*30||i===125*30) assert.equal(p.nap>.95,mode==='idle');
      if (i===126*30) mouse[3]=2;
    }
    assert.ok(p.nap<.001 && p.relax<.005);
  }
});
