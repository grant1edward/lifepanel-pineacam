# LifePanel 0.9.6 OpenClaw 预览版

## 已验证的接法

- 松果 CAM 负责触控、唤醒、麦克风、实时语音和摄像头。MiniCPM-O5 仍通过设备已绑定的 MAP 账户运行。
- 真正的 OpenClaw Gateway 在电脑上运行。有三个独立的 Agent 工作区，分别是 LifePanel 个人小龙虾、爸爸和妈妈。家庭资料是比赛示例。LifePanel 可以把家庭问题交给相应的 Agent，也可以让个人 Agent 规划或整理一个具体问题。
- 家庭和个人工具在桌面和实时探索共用。接通时家庭页显示「OpenClaw 已连接」。桌面会播报稍后完成的结果，并显示文字气泡。
- 带着松果离开电脑时，内置家庭示例可继续演示。此时家庭答复不会经过 OpenClaw。实时语音和按需看图仍需要松果联网并保有有效的 MAP 绑定。

这台松果测得 Linux 总内存约 447 MB，空闲时约 319 MB。此次电脑上的 OpenClaw Gateway 进程占用约 835 MB 工作集，所以本版把 Gateway 放在电脑。板上运行完整 Gateway 和音视频并行的方案未验证。

## 连接方向

1. 松果上的 LifePanel 工具调用设备本地回环端口 `18801`，SSH 反向转发到主机的 LifePanel 桥接服务。
2. 桥接服务使用 OpenClaw Gateway 的 `/v1/chat/completions`，按固定 Agent ID 调用。Gateway 仅监听主机回环 `18803`。
3. Gateway 的文本模型服务通过 SSH 转发到松果本地 `18802`。该服务使用松果已有的设备签名调用 MiniCPM-O5。设备凭证保留在松果上，Gateway 管理令牌保留在电脑上。

## 启动和配对

主机需要实际安装的 OpenClaw 和支持的 Node，松果需安装 LifePanel 0.9.6，并已绑定 MAP。`openclaw_runtime.py` 会启动一套单独的示例 Agent 工作区，现有 OpenClaw 会话和配置不受影响。

1. 生成两个独立的随机令牌，分别保存为 `provider.token` 和 `device.token`。把前者和 `openclaw_map_provider.py` 上传到板上的私有目录。在板上运行 `python3 openclaw_map_provider.py --port 18802 --token-file provider.token`。
2. 从电脑建立转发，把 `BOARD_IP` 换成松果地址。两端只监听回环地址。

   ```sh
   ssh -NT -o ExitOnForwardFailure=yes -L 127.0.0.1:18802:127.0.0.1:18802 -R 127.0.0.1:18801:127.0.0.1:18801 root@BOARD_IP
   ```

3. 在电脑运行 `python openclaw_runtime.py --cli /path/to/openclaw.mjs --node /path/to/node --provider-url http://127.0.0.1:18802/v1 --model minicpm-o5-text --provider-token-file provider.token --device-token-file device.token --gateway-port 18803 --bridge-port 18801`。
4. 在松果 `$HOME/.local/state/lifepanel-cam/family-gateway.json` 配置桥接地址 `http://127.0.0.1:18801`，`token` 填主机 `device.token` 对应的值。示例角色可设 `sample_family: true`，使家庭页继续展示示例群聊。需要在电脑断开后回到设备内置家庭示例时，再设 `fallback_demo: true`，并开启已有的 `desktop-family-demo` 标记。

个人 Agent 默认只收到这次交办的问题。另行开启 `share_recent` 才会向个人 Agent 提供当前一小时内的有限要点。这个选项会把这些要点交给配置的 Agent 与模型服务。家庭 Agent 始终只收到对应的提问。

## 设备测试记录

松果 CAM 上使用实际的 LifePanel 工具入口，经电脑 OpenClaw Gateway 和板子的 MAP 签名调用了三个 Agent。个人 Agent 返回了一步收音机检查建议，妈妈角色回复周六下午三点后方便，爸爸角色回复周六上午方便。三个任务均进入完成状态，个人和家庭结果可在同一份任务状态中继续查询。

[OpenClaw Gateway 接口](https://docs.openclaw.ai/gateway/openai-http-api)
