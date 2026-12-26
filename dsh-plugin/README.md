# 给桃信接上千问

双击日鞠打开桃信，选用千问时，桌宠通过这台电脑上的 DeepSeek Harness（DSH）收发消息。聊天窗口放大、缩小，用的都是「日鞠」工作区里的同一段对话。

这个插件用 `Qwen4-35B-A3B`。先在 DSH 里配好你自己的千问服务，用这个模型发一条消息，确认能收到回复。只用桌宠、面捕，或在桃信里选 Codex，可以跳过这个插件。

## 安装插件

先把项目放到打算长期使用的位置。安装脚本会把这个目录登记到 DSH，以后启动时还要回来读这里的文件。如果装完就把解压出来的文件夹删掉，DSH 下次就找不到插件了。

1. 安装 Windows 版 DeepSeek Harness `0.2.2-rc.1`，打开一次。另装好 Node.js，确认在终端里能运行 `node`。
2. 在 DSH 的桌面配置里添加提供方 `himari-qwen`，填入你信任的 HTTPS 服务地址和上面的模型名。服务需要支持 OpenAI 兼容的聊天接口和 `xhigh` 思考档位。`apiKeyEnv` 填的是凭据名，密钥本身保存在 DSH 或同名的 Windows 用户环境变量里。
3. 在项目根目录（能看到 scripts 文件夹的那一层）打开终端，执行 `node scripts/install-dsh.cjs`。脚本会为日鞠单独创建或更新 `himari` 配置，登记插件和角色预设，检查 DSH 能否读到这两项。
4. 看到“日鞠插件已登记”以后，打开桌宠，在「桃信模型」里选千问，双击日鞠。第一次打开桃信时，如果日鞠的 DSH 后台还没运行，桌宠会启动它。

新建对话、接着上次的对话聊，或者发送新消息之前，插件都会检查模型设置，把千问的思考档位设为 `xhigh`。

## 配置单独放在文件里

如果平时把模型配置放在另一个文件里，把第三步的命令换成 `node scripts/install-dsh.cjs --provider-patch <配置文件>`。把尖括号和里面的字一起换成文件路径。路径里有空格时，用双引号把路径括起来。

只在本地配置文件中填写实际地址。下面的 `https://api.example.invalid/v1` 是占位符，安装前要换成自己的服务地址。假如你给密钥起的名字是 `HIMARI_QWEN_API_KEY`，就在 `apiKeyEnv` 后面填这个名字。密钥本身留在 DSH 或环境变量里。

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

如果脚本找不到已经安装好的 DSH，可以在命令后加 `--dsh-executable <DeepSeek Harness.exe 路径>`。这个参数只指定从哪里启动程序，配置和工作区仍然放在当前选定的 DSH 数据目录下。

## 聊天记录和角色设定

DSH 保存消息和操作记录。回答问题时，插件会把角色设定和需要的聊天上下文发给所配置的模型服务。日鞠能使用 DSH 自带的文件工具和 PowerShell。遇到需要你确认的操作，桃信会显示工具名和操作说明，你可以选「允许一次」或「拒绝」。

第一次安装时，DSH 会在自己的数据目录下建一个 `himari-pet/workspace` 文件夹。里面的 `AGENTS.md` 写着日鞠的说话方式和你明确让她记住的事情。仓库里放的是通用模板。已经用过旧版插件的，安装脚本会沿用原工作区，保留你自己的角色设定和记忆。

要改日鞠的语气，改工作区里的那份文件。更新插件代码后，重启加载这个插件的 DSH，改动才会生效。`cordis.patch.yml` 负责向 DSH 登记桌宠和本机后台的连接，以及日鞠的专用预设。具体格式见 [DSH 的 Bundle 安装说明](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/user/develop/basic/publish.md)。
