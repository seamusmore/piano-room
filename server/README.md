# 钢琴房服务端

服务端运行 HTTP API、WebSocket 和浏览器页面。Hermes 插件负责读取乐谱、缓存乐句和逐句推送，参见[架构说明](../docs/architecture.md)。

## Linux 用户级 systemd 安装

需要 Python 3.10 或更高版本、venv、pip 和可用的 `systemctl --user`。将仓库放在长期保留的位置，从仓库根目录执行以下命令。

```bash
bash deploy/install.sh
```

安装器在 `server/.venv/` 中安装服务端依赖，按当前仓库路径生成用户服务单元，并重新加载 systemd。遇到不同内容的已有单元或符号链接时，安装器会保留原文件并退出。已有部署可以继续使用原服务和原曲库路径。

将本机钢琴采样放入 `server/static/samples/`。安装脚本会根据 [Tone.Sampler 的 urls](templates/index.html) 列出缺失的文件，完整采样共 27 个 MP3 文件。页面还需要能够加载 Tone.js。仓库只提供采样目录，缺少采样时浏览器无法正常发声。

```bash
bash deploy/start.sh
curl -fsS http://127.0.0.1:8768/api/health
```

启动脚本启用并启动用户服务。健康检查返回 `{"ok": true}` 后，在浏览器打开 `http://127.0.0.1:8768/`。服务监听 `0.0.0.0:8768`，接口没有身份验证，请限制到可信网络。跨网络访问可使用 SSH 隧道。

健康检查只验证 HTTP 服务。浏览器连接后，可用 `curl -fsS http://127.0.0.1:8768/api/status` 检查 `ws_connected`。若已连接却没有声音，请检查页面的音频权限、Tone.js 和采样文件的加载情况。

## 从旧目录升级

部署脚本和用户服务模板已从 `server/` 移到 `deploy/`。运行 `bash deploy/install.sh` 时，安装器会将模板中的 `@SERVER_DIR@` 替换为当前仓库的实际服务路径。旧部署保留原服务单元时，继续使用该单元中的工作目录、虚拟环境和采样目录。插件曲库可独立配置。

## 前台启动

在仓库根目录用独立的 Python 环境运行以下命令。

```bash
python -m pip install -r server/requirements.txt
python server/server.py
```

## 日常管理

```bash
# 查看日志
journalctl --user -u piano-room -n 50 --no-pager
# 应用代码更新
systemctl --user restart piano-room
# 临时停止
systemctl --user stop piano-room
# 停止并取消自动启动
bash deploy/stop.sh
```

[接口说明](../docs/api.md) · [Hermes 插件](../plugin/README.md) · [设计记录](../docs/hermes-integration-plan.md)

## 许可证

MIT License

## 作者

露娜 🌙 & 谢宏
