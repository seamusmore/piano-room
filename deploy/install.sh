#!/usr/bin/env bash
# 安装当前仓库的服务端。启动服务由 start.sh 单独完成。
set -euo pipefail

deploy_dir=$(cd -- "$(dirname -- "$0")" && pwd -P)
server_dir=$(cd -- "$deploy_dir/../server" && pwd -P)
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
unit="$unit_dir/piano-room.service"

command -v systemctl >/dev/null || { echo "需要 systemd 用户服务。" >&2; exit 1; }
command -v python3 >/dev/null || { echo "需要 Python 3 和 venv。" >&2; exit 1; }

# 保留已有部署和手工定制的单元，避免把运行中的服务切换到其他工作目录。
mkdir -p "$unit_dir"
tmp=$(mktemp "$unit_dir/.piano-room.XXXXXXXX")
trap 'rm -f -- "$tmp"' EXIT
python3 - "$deploy_dir/piano-room.service" "$server_dir" > "$tmp" <<'PY'
from pathlib import Path
import sys

template, server = sys.argv[1:]
if any(c in server for c in '\n\r\t"\\$') or server != server.strip():
    sys.exit("服务路径包含特殊字符，请选择普通目录。")
print(Path(template).read_text(encoding="utf-8").replace("@SERVER_DIR@", server.replace("%", "%%")), end="")
PY
if [[ -L "$unit" ]] || { [[ -e "$unit" ]] && ! cmp -s "$tmp" "$unit"; }; then
    echo "已保留已有服务文件 $unit。请先核对部署路径和自定义设置。" >&2
    exit 1
fi

mkdir -p "$server_dir/static/samples"
if [[ ! -x "$server_dir/.venv/bin/python" ]]; then
    python3 -m venv "$server_dir/.venv"
fi
"$server_dir/.venv/bin/python" -m pip install -r "$server_dir/requirements.txt"
if [[ ! -e "$unit" ]]; then
    install -m 0644 "$tmp" "$unit"
fi
systemctl --user daemon-reload

python3 - "$server_dir" <<'PY'
from pathlib import Path
import re
import sys

server = Path(sys.argv[1])
page = (server / "templates/index.html").read_text(encoding="utf-8")
samples = server / "static/samples"
required = set(re.findall(r"[A-G]s?\d\.mp3", page))
missing = sorted(name for name in required if not (samples / name).is_file())
if missing:
    print(f"请在 {samples} 补齐 {len(missing)} 个钢琴采样文件。", file=sys.stderr)
    print(", ".join(missing), file=sys.stderr)
PY
printf '服务已安装。启动命令为 bash %q\n' "$deploy_dir/start.sh"
