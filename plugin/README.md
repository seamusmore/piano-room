# piano-room · Hermes 插件

插件在 Hermes 所在机器读取 MIDI，分句后将音符保存在插件进程中。露娜掌握全曲结构，逐句决定诠释参数。插件按乐句编号取出事件，推送到独立的钢琴房服务。

## 安装和更新

```bash
hermes plugins install seamusmore/piano-room/plugin --enable
```

安装器从 `plugin.yaml` 读取 `mido>=1.3,<2` 依赖，按提示确认。安装源末尾的 `/plugin` 指向插件目录，安装后的名称为 `piano-room`。

安装或改配置后，开启新会话。使用消息网关时运行 `hermes gateway restart`。插件启用后会自动注册 [SKILL.md](SKILL.md)，技能名为 `piano-room:piano-room`。

## 从旧版升级

- 通过 Git 从本仓库的 `plugin/` 子目录安装时，执行 `hermes plugins update piano-room`。
- 手动复制安装或早期从仓库根目录安装时，先备份本地改动并核对曲库路径。将旧插件目录移出 Hermes 的插件搜索路径，再按上方命令从 `plugin/` 子目录安装。保留曲库和服务端目录。
- 1.1.0 延续原来的服务地址、曲库位置和七个工具名。若服务端位于另一台机器，设置 `server_url`，并让 `music_root` 指向 Hermes 本机的曲库。

## 配置

在 Hermes 桌面端的插件设置页，或运行 `hermes plugins config piano-room` 编辑以下两项。

| 设置 | 默认值 | 说明 |
| --- | --- | --- |
| `server_url` | `http://127.0.0.1:8768` | 钢琴房服务地址，支持 HTTPS 和反向代理路径。插件会补齐 `/api`。 |
| `music_root` | `/mnt/piano-room` | Hermes 本机的曲库根目录，支持绝对路径和 `~`。在其下创建 `presets/` 存放 MIDI。 |

例如在 Windows 中将 `music_root` 设为 `F:/piano-room` 后，`presets/example.mid` 对应 `F:/piano-room/presets/example.mid`。远程服务只接收当前乐句及其参数，曲库留在 Hermes 本机。

## 工具

| 工具 | 作用 |
| --- | --- |
| `piano_status` | 检查服务状态及浏览器连接 |
| `piano_parse` | 本地读取全曲、分句、缓存并返回乐句结构 |
| `piano_stream_seed` | 发送第一句，启动调度 |
| `piano_stream_push` | 追加当前诠释好的乐句 |
| `piano_stream_close` | 标记推送结束，队列继续执行到末尾 |
| `piano_pause` | 暂停演奏 |
| `piano_stop` | 停止演奏 |

乐谱演奏时，每次传 `phrase_index` 和诠释参数。重新读谱会替换当前缓存，进程重启后需要重新读谱。详见[接口说明](https://github.com/seamusmore/piano-room/blob/main/docs/api.md)。
