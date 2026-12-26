import { constants, copyFileSync, existsSync, mkdirSync, readFileSync, realpathSync } from 'node:fs';
import { homedir } from 'node:os';
import { isAbsolute, join } from 'node:path';

const template = new URL('./persona/AGENTS.md', import.meta.url);

export function resolveWorkspace(config) {
    const dshHome = process.env.DSH_HOME || join(homedir(), '.dsh');
    const storage = join(dshHome, 'himari-pet');
    const location = join(storage, 'workspace.json');
    const installed = existsSync(location) ? JSON.parse(readFileSync(location, 'utf8')).workspacePath : undefined;
    const workspace = config?.workspacePath ?? installed ?? join(storage, 'workspace');
    if (typeof workspace !== 'string' || !isAbsolute(workspace)) {
        throw new Error('日鞠工作区必须使用本机绝对路径');
    }
    mkdirSync(workspace, { recursive: true });
    try {
        copyFileSync(template, join(workspace, 'AGENTS.md'), constants.COPYFILE_EXCL);
    } catch (error) {
        if (error.code !== 'EEXIST') throw error;
    }
    return realpathSync(workspace);
}
