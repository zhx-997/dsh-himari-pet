import { lstatSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { resolveWorkspace } from './workspace.mjs';

export const name = 'himari-workspace-card';
export const inject = ['systemPrompt'];
export const cardSection = 'deployment:persona-prefix';

export function apply(ctx, config) {
    const workspacePath = resolveWorkspace(config);
    const file = join(workspacePath, 'AGENTS.md');
    ctx.effect(() => ctx.systemPrompt.section({
        name: cardSection,
        order: ctx.systemPrompt.getSectionOrder('DEPLOYMENT_PERSONA_PREFIX'),
        interpolate: false,
        text: () => {
            const info = lstatSync(file);
            if (!info.isFile() || info.size > 32768) throw new Error('日鞠人格卡文件无效或超过 32 KB');
            const card = readFileSync(file, 'utf8').trim();
            if (!card.startsWith('# 日鞠人格卡')) throw new Error('日鞠人格卡标题缺失');
            return card;
        },
    }), 'himari-workspace-card.section');

    ctx.on('agent/pre-step', async (_input, next) => {
        const decision = await next();
        if (decision.kind !== 'reject' && decision.messages.some(message => message.source?.kind === 'agent-instructions')) {
            throw new Error('DSH 检查到日鞠工作区以外的自动说明，已中止该消息');
        }
        return decision;
    }, { prepend: true });
}
