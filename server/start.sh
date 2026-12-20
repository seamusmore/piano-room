#!/bin/bash
# piano-room 启动脚本 — 用户级 systemd
set -e

echo "🎹 启动露娜钢琴房..."
systemctl --user daemon-reload
systemctl --user enable --now piano-room
echo "✅ 露娜钢琴房已启动"
systemctl --user status piano-room --no-pager | head -5
