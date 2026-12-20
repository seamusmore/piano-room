#!/bin/bash
# piano-room 停止脚本 — 用户级 systemd
set -eu

echo "🎹 停止露娜钢琴房..."
systemctl --user stop piano-room
systemctl --user disable piano-room
echo "✅ 已停止"
