import assert from 'node:assert/strict';
import test from 'node:test';
import { chatParts, splitQuote, teacherText } from './index.mjs';

test('共享记录与台词一起提供给千问，历史只显示发出的正文', () => {
    const parts = chatParts('我怎么称呼？', '老师，早上好。', [{标题:'称呼', 记录:'老师'}]);
    assert.equal(teacherText(parts), '我怎么称呼？');
    assert.ok(parts[0].text.includes('"记录":"老师"'));
    assert.ok(parts[0].text.includes('早上好'));
    assert.ok(!chatParts('你好')[0].text.includes('存'));
});

test('桌面台词归日鞠，历史中老师的消息保持原文', () => {
    const quote = '日鞠刚才的桌面消息「我有两张票哦。」\n老师发来 另一张呢？';
    const { message, bubble } = splitQuote(quote);
    const parts = chatParts(message, bubble);
    assert.equal(teacherText([{ type: 'text', text: quote }]), message);
    assert.match(parts[0].text, /日鞠（你）说过 "我有两张票哦。"/);
    assert.equal(teacherText(parts), '另一张呢？');
    assert.equal(teacherText(chatParts('晚安')), '晚安');
    assert.ok(!chatParts('晚安')[0].text.includes('两张票'));
});

test('保留此前版本的单段消息和多段正文', () => {
    const first = { type: 'text', text: '咦？' };
    assert.equal(teacherText([first]), first.text);
    assert.equal(teacherText([first, { type: 'text', text: '真的？' }]), '咦？真的？');
});
