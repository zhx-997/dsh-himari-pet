# 桃信与 DeepSeek Harness 集成

桌面应用通过本机 HTTP 接口连接 DeepSeek Harness（DSH）。插件管理日鞠专用会话，将角色设定和对话上下文提交给千问服务，并将回复或工具确认请求返回桃信。切换聊天窗口尺寸时沿用同一会话。仅使用桌宠、面捕或 Codex 后端时无需安装此插件。

## 依赖与配置

- Windows 版 DeepSeek Harness `0.2.2-rc.1`，安装后至少启动一次。终端需能执行 `node`。
- 默认提供方标识为 `himari-qwen`，模型为 `Qwen4-35B-A3B`，默认推理档位为 `xhigh`。可选用 DSH 中配置的其他模型。服务应支持 HTTPS、OpenAI 兼容聊天接口和所选推理档位。
- `apiKeyEnv` 填写凭据名称。实际密钥保存在 DSH 或同名的 Windows 用户环境变量中。

下列 YAML 示例中的 `https://api.example.invalid/v1` 是占位地址。安装前在本地替换为实际使用的模型服务地址。示例中的凭据名为 `HIMARI_QWEN_API_KEY`。

```yaml
- id: llm-pi-ai
  name: '@deepseek-ai/dsh-llm-pi-ai'
  config:
    providers:
      himari-qwen:
        api: openai-completions
        baseURL: https://api.example.invalid/v1
        apiKeyEnv: HIMARI_QWEN_API_KEY
        models:
          - id: Qwen4-35B-A3B
            input: [text]
            reasoningEfforts: { xhigh: xhigh }
            compat: { thinkingFormat: openai, supportsReasoningEffort: true }
```

## 安装与验证

1. 在 DSH 中使用上述模型完成一次对话，确认服务地址、网络和凭据有效。
2. 将应用或源码放到长期使用的目录。在「记忆与设置 → 千问服务」填写提供方、模型和推理档位，登记插件。也可在项目根目录运行 `node scripts/install-dsh.cjs`。[安装脚本](../scripts/install-dsh.cjs)读取桌面配置，创建或更新独立的 `himari` 配置，登记本地插件并检查专用预设。
3. 终端显示「日鞠插件已登记」后，启动桌面应用，在「桃信模型」中选择千问。双击桌宠打开桃信，发送消息并检查回复。桌宠按需启动 DSH 后台。
4. 关闭并重新打开桃信，确认能够恢复上一条消息。插件在新建、恢复会话和发送消息前检查模型及推理档位。

模型配置单独保存时，使用 `node scripts/install-dsh.cjs --provider-patch <配置文件>`。DSH 未安装在默认位置时，追加 `--dsh-executable <DeepSeek Harness.exe 路径>`。尖括号及其内容应整体替换为实际路径，含空格的路径用双引号包围。可执行文件位置与 DSH 数据目录独立设置。

使用 `--provider`、`--model`、`--effort` 指定模型配置。可用 `--endpoint` 核对 HTTPS 地址，与 DSH 配置不一致时终止登记。DSH 从登记的应用或项目目录加载插件。移动目录后需重新登记，更新插件后需重启对应的 DSH 后台。

## 本机接口与数据

[插件](index.mjs)监听本机回环地址的动态端口。[桌面客户端](../desktop/bapet/himari_dsh.py)读取连接信息，通过 Bearer 令牌验证请求。端口与令牌由运行中的插件生成，不应随源码或日志发布。

| 接口 | 请求 | 用途 |
|---|---|---|
| `GET /history` | 无请求体 | 读取当前会话、等待状态和待确认操作 |
| `POST /chat` | `message`、`requestId`、可选的 `notes` | 提交消息和本轮匹配的共享记忆，按请求标识关联响应 |
| `POST /approval` | `id`、`decision` | 对指定操作返回「允许一次」或「拒绝」 |

DSH 保存聊天和操作记录。默认工作区位于 DSH 数据目录下的 `himari-pet/workspace`，其中的 `AGENTS.md` 保存角色设定与用户明确要求保留的记忆。首次启动时复制[通用模板](persona/AGENTS.md)。升级时沿用已有工作区和角色文件，修改角色设定应编辑工作区副本。

[`cordis.patch.yml`](cordis.patch.yml) 登记本机连接和日鞠预设。该预设可使用 DSH 文件工具和 PowerShell。需要确认时，桃信显示工具名及操作说明。格式参考 [DSH Bundle 安装说明](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/user/develop/basic/publish.md)。
