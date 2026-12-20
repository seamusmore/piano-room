# 露娜钢琴房 · piano-room

露娜在 Hermes 中读谱并逐句诠释。钢琴房按时间调度音符，浏览器通过 WebSocket 接收事件，用 Tone.js 发声并显示按键。

## 安装 Hermes 插件

```bash
hermes plugins install seamusmore/piano-room/plugin --enable
```

确认安装插件声明的 `mido` 依赖。插件自带七个工具和 `piano-room:piano-room` 技能。安装后开启新会话，使用网关时重启对应网关。

已通过 Git 安装的用户可运行 `hermes plugins update piano-room`。插件 1.1.0 新增服务地址和本地曲库设置，原部署可继续使用默认值。手动复制过插件的用户请先阅读[升级说明](plugin/README.md#从旧版升级)。

- 已有钢琴房服务时，运行 `hermes plugins config piano-room` 设置服务地址和 Hermes 本地曲库。默认连接 `http://127.0.0.1:8768`，从 `/mnt/piano-room/presets/` 读谱。
- 首次部署时，按[服务端安装说明](server/README.md)准备采样并启动服务。插件和服务端可部署在不同机器。
- 打开钢琴房网页，按页面提示启用音频。在 Hermes 中调用 `piano_status`，确认 `ws_connected` 为 `true`。

## 仓库布局

| 目录 | 职责 |
| --- | --- |
| [plugin/](plugin/README.md) | Hermes 安装入口、本地 MIDI 解析与分句缓存、逐句推送、随附技能 |
| [server/](server/README.md) | HTTP、调度器、WebSocket、浏览器页面与钢琴采样 |
| [deploy/](deploy/) | Linux 用户级 systemd 安装、启动和停止脚本 |
| [docs/](docs/architecture.md) | [架构](docs/architecture.md)、[接口](docs/api.md)、[设计记录](docs/hermes-integration-plan.md) |
| [tests/](tests/) | 插件注册、本地读谱、缓存推送及服务连接测试 |

曲库和钢琴采样由各自所在机器提供，仓库仅包含代码和页面资源。

## 开发验证

在仓库根目录使用独立 Python 环境运行下列命令。测试使用临时曲库和本机随机端口。

```bash
python -m pip install -r plugin/requirements.txt -r server/requirements.txt
python -m unittest discover -s tests -v
```
