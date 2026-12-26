const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { randomUUID } = require('node:crypto');
const { spawnSync } = require('node:child_process');
const { createRequire } = require('node:module');
const { parseArgs } = require('node:util');

const packageName = '@dsh-local/himari-pet-bridge';
const providerId = 'himari-qwen';
const modelId = 'Qwen4-35B-A3B';
const appVersion = '0.2.2-rc.1';
const profileName = 'himari';
const root = path.resolve(__dirname, '..');
const plugin = path.join(root, 'dsh-plugin');
const dshHome = path.resolve(process.env.DSH_HOME || path.join(os.homedir(), '.dsh'));
const desktop = path.join(dshHome, 'profiles', 'desktop');
const profile = path.join(dshHome, 'profiles', profileName);
const storage = path.join(dshHome, 'himari-pet');
const options = parseArgs({ options: {
    'provider-patch': { type: 'string' },
    'dsh-executable': { type: 'string' },
    help: { type: 'boolean', short: 'h' },
} }).values;
const executable = path.resolve(options['dsh-executable'] ?? path.join(dshHome, 'desktop-app', appVersion, 'DeepSeek Harness.exe'));
const runtime = path.join(path.dirname(executable), 'resources', 'app.asar', 'dsh', 'node_modules', '@deepseek-ai');
const entry = path.join(runtime, 'dsh-desktop-host', 'lib', 'cli.js');

const childEnvironment = {
    ...process.env,
    DSH_HOME: dshHome,
    ELECTRON_RUN_AS_NODE: '1',
    npm_config_offline: 'true',
    npm_config_ignore_scripts: 'true',
};

function launch(args, cwd = root) {
    const child = spawnSync(executable, args, {
        cwd, env: childEnvironment, windowsHide: true, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024,
    });
    if (child.error) throw child.error;
    return child;
}

function run(args, label) {
    const child = launch(args);
    if (child.status !== 0) throw new Error(`${label}失败，DSH 返回 ${child.status ?? child.signal}。`);
    return child.stdout;
}

function writeAtomic(filename, content) {
    const temporary = `${filename}.${randomUUID()}.tmp`;
    fs.writeFileSync(temporary, content, { encoding: 'utf8', mode: 0o600, flag: 'wx' });
    fs.renameSync(temporary, filename);
}

function ownFields(value, fields) {
    return Object.fromEntries(fields.filter(field => value?.[field] !== undefined).map(field => [field, value[field]]));
}

function findRoute(yaml, file) {
    const rows = yaml.parse(fs.readFileSync(file, 'utf8'), { logLevel: 'silent' });
    if (!Array.isArray(rows)) throw new Error('提供方配置必须是 DSH 的 YAML 配置列表。');
    const candidates = rows.flatMap(row => row?.insert ?? [row]);
    const provider = candidates.findLast(row => row?.id === 'llm-pi-ai' && row.config?.providers?.[providerId]);
    const route = provider?.config?.providers?.[providerId];
    const model = route?.models?.find(entry => entry.id === modelId);
    if (!model || typeof route.baseURL !== 'string' || route.api !== 'openai-completions' ||
        typeof route.apiKeyEnv !== 'string' || !/^[A-Za-z_][A-Za-z0-9_]*$/.test(route.apiKeyEnv)) {
        throw new Error('请在 DSH 的 himari-qwen 配置中填写模型、HTTPS 服务地址和 apiKeyEnv 凭据名称。');
    }
    if (!URL.canParse(route.baseURL)) throw new Error('千问服务地址格式不正确。');
    const endpoint = new URL(route.baseURL);
    if (endpoint.protocol !== 'https:' || endpoint.username || endpoint.password ||
        endpoint.search || endpoint.hash || endpoint.hostname.endsWith('.invalid')) {
        throw new Error('请填写实际使用的 HTTPS 地址，密钥单独保存在 DSH 或环境变量里。');
    }
    const baseURL = endpoint.href.replace(/\/$/, '');
    const modelOptions = ownFields(model, ['contextWindow', 'maxTokens', 'input']);
    modelOptions.reasoningEfforts = { ...model.reasoningEfforts, xhigh: 'xhigh' };
    modelOptions.compat = { thinkingFormat: 'openai', supportsReasoningEffort: true };
    const routeOptions = ownFields(route, ['defaultContextWindow', 'defaultMaxTokens', 'retryPolicy']);
    return {
        displayName: '日鞠 · 千问', api: 'openai-completions', baseURL, apiKeyEnv: route.apiKeyEnv,
        ...routeOptions,
        models: [{ id: modelId, name: modelId, ...modelOptions }],
    };
}

function installProfile() {
    const yaml = createRequire(entry)('yaml');
    const sourcePatch = path.resolve(options['provider-patch'] ?? path.join(desktop, 'cordis.patch.yml'));
    const route = findRoute(yaml, sourcePatch);
    const patchFile = path.join(profile, 'cordis.patch.yml');
    const manifestFile = path.join(profile, 'package.json');
    const original = fs.existsSync(patchFile) ? fs.readFileSync(patchFile, 'utf8') : '[]';
    const patch = yaml.parseDocument(original.trim() || '[]', { logLevel: 'silent' });
    if (patch.errors.length || !yaml.isSeq(patch.contents)) throw new Error('无法读取现有 himari 配置列表。');

    const legacy = patch.contents.items.flatMap(row => row.get?.('insert', true)?.items ?? [row]);
    const oldBridge = legacy.find(row => row.get?.('id') === 'himari-pet-bridge');
    if (oldBridge && oldBridge.get('name') !== packageName) throw new Error('现有 himari 已有同名的其他连接插件。');
    const oldWorkspace = oldBridge?.get('config', true)?.get?.('workspacePath');
    if (oldWorkspace !== undefined && (typeof oldWorkspace !== 'string' || !path.isAbsolute(oldWorkspace))) {
        throw new Error('现有日鞠工作区路径无效。');
    }

    if (!fs.existsSync(manifestFile)) {
        run(['--expose-internals', entry, '--profile', profileName, '--from-default-profile', 'web', '--dump-config'], '创建日鞠后台配置');
    }
    const manifest = JSON.parse(fs.readFileSync(manifestFile, 'utf8'));
    if (!manifest.dsh?.profile?.bundles?.includes('@deepseek-ai/dsh-web-app')) {
        throw new Error('现有 himari 配置缺少 DSH 的网页后台组件。请保留现有配置，另行处理这项冲突。');
    }
    run(['--expose-internals', entry, 'plugin', '--profile', profileName, 'add', `link:${plugin}`], '登记日鞠插件');

    if (oldWorkspace) {
        fs.mkdirSync(storage, { recursive: true });
        writeAtomic(path.join(storage, 'workspace.json'), JSON.stringify({ workspacePath: oldWorkspace }) + '\n');
    }

    // 已使用旧版安装方式的用户由此迁移到正式的 DSH bundle。
    for (const row of patch.contents.items) {
        const insert = row.get?.('insert', true);
        if (yaml.isSeq(insert)) {
            insert.items = insert.items.filter(item => !['himari-pet-bridge', 'preset-himari'].includes(item.get?.('id')));
        }
    }
    patch.contents.items = patch.contents.items.filter(row => {
        const id = row.get?.('id');
        const insert = row.get?.('insert', true);
        return !['himari-pet-bridge', 'preset-himari'].includes(id) && !(yaml.isSeq(insert) && !insert.items.length);
    });

    const defaults = patch.contents.items.find(row => row.get?.('id') === 'agent-default-model');
    const defaultConfig = { provider: providerId, model: modelId, reasoningEffort: 'xhigh' };
    if (defaults) defaults.set('config', patch.createNode(defaultConfig));
    else patch.contents.add(patch.createNode({ id: 'agent-default-model', config: defaultConfig }));

    const provider = patch.contents.items.find(row => row.get?.('id') === 'llm-pi-ai');
    if (provider) {
        provider.setIn(['config', 'providers', providerId], patch.createNode(route));
    } else {
        patch.contents.add(patch.createNode({
            id: 'llm-pi-ai', name: '@deepseek-ai/dsh-llm-pi-ai', config: { providers: { [providerId]: route } },
        }));
    }
    writeAtomic(patchFile, patch.toString({ lineWidth: 0 }));

    const effective = run(['--expose-internals', entry, '--profile', profileName, '--dump-config'], '检查日鞠配置');
    const rows = yaml.parse(effective, { logLevel: 'silent' });
    if (!rows.some(row => row.id === 'himari-pet-bridge') || !rows.some(row => row.id === 'preset-himari')) {
        throw new Error('DSH 没有读到日鞠插件或专用预设。');
    }
    console.log('日鞠插件已登记。启动桌宠并双击日鞠即可连接。');
}

if (options.help) {
    console.log('用法：node scripts/install-dsh.cjs [--provider-patch DSH配置文件] [--dsh-executable DSH程序路径]');
} else if (process.platform !== 'win32' || !fs.existsSync(executable)) {
    throw new Error(`请先安装并打开一次 Windows 版 DeepSeek Harness ${appVersion}。`);
} else if (fs.realpathSync(process.execPath).toLowerCase() !== fs.realpathSync(executable).toLowerCase()) {
    const child = launch([__filename, ...process.argv.slice(2)], process.cwd());
    process.stdout.write(child.stdout);
    process.stderr.write(child.stderr);
    process.exitCode = child.status ?? 1;
} else {
    installProfile();
}
