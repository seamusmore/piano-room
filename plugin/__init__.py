"""
piano-room 插件 — Hermes Agent 侧工具注册
===========================================

注册工具供大脑通过飞书调用:
  - piano_pause        暂停/继续
  - piano_stop         停止
  - piano_status       查询状态
  - piano_parse        在 Hermes 本地读谱、分句和缓存
  - piano_stream_seed  推第一段到手指队列（seed）
  - piano_stream_push  追加一段到手指队列（phrase）
  - piano_stream_close 收尾关闭流
"""

from .scripts.controller import (
    configure, pause, stop, status,
    parse_section, push_seed, push_phrase, close_stream,
)

import json

# ── 工具 JSON Schema ──

PIANO_STOP_SCHEMA = {
    "name": "piano_stop",
    "description": "立即停止钢琴演奏。",
    "parameters": {"type": "object", "properties": {}},
}

PIANO_PAUSE_SCHEMA = {
    "name": "piano_pause",
    "description": "暂停/继续钢琴演奏。",
    "parameters": {"type": "object", "properties": {}},
}

PIANO_STATUS_SCHEMA = {
    "name": "piano_status",
    "description": "查询钢琴房状态（是否在演奏、浏览器是否连接）。",
    "parameters": {"type": "object", "properties": {}},
}

PIANO_PARSE_SCHEMA = {
    "name": "piano_parse",
    "description": "解析MIDI全曲，自动断句，返回按乐句分组的events。准备阶段调用一次即可。",
    "parameters": {
        "type": "object",
        "properties": {
            "midi_path": {"type": "string", "description": "MIDI文件路径，如 presets/hanon_01.mid"},
        },
        "required": ["midi_path"],
    },
}

PIANO_STREAM_SEED_SCHEMA = {
    "name": "piano_stream_seed",
    "description": "推第一段到手指队列，启动演奏。推荐用 phrase_index 模式（先 piano_parse 缓存 events，这里只传 index + personality）。也可直接传 events（旧模式）。简单场景只传 phrase_index（原样透传）。复杂场景同时传 personality（三层渲染）。tempo_scale 控制变速（1.0=原速, 0.75=3/4速度, 0.5=半速）。",
    "parameters": {
        "type": "object",
        "properties": {
            "phrase_index": {
                "type": "integer",
                "description": "乐句索引（0~total_phrases-1）。推荐用法：piano_parse 后用 index 取 events，不用重写。必须先调过 piano_parse。",
            },
            "events": {
                "type": "array",
                "description": "音符事件列表（绝对时间）。旧模式直接传 events。新模式用 phrase_index 替代。",
            },
            "personality": {
                "type": "object",
                "description": "诠释参数（露娜的演奏指纹）。弹真实曲目时必传，测试和弦时可省略。默认全0（无修饰）。",
                "properties": {
                    "phrase_end_ritard": {"type": "number", "description": "乐句结尾渐慢比例 0.0~0.05"},
                    "left_hand_lag_ms": {"type": "integer", "description": "左手延迟触键毫秒 0~20"},
                    "velvet_touch_bias": {"type": "integer", "description": "力度偏柔偏移 -15~0"},
                    "subito_intimacy": {"type": "number", "description": "突然降到pp的概率 0.0~0.3"},
                    "hesitation_on_sixth_ms": {"type": "integer", "description": "六级音犹豫毫秒 0~50"},
                    "pedal_extend_ms": {"type": "integer", "description": "踏板延音毫秒，加到 hold_ms 上算 sustain_ms"},
                    "velocity_jitter": {"type": "integer", "description": "力度随机抖动幅度，和弦自动跳过"},
                    "timing_jitter_ms": {"type": "integer", "description": "时值随机抖动毫秒，和弦自动跳过"},
                },
            },
            "interpretation_map": {
                "type": "object",
                "description": "可选。乐句级诠释图谱：rubato曲线、dynamics渐变、moments覆盖。复杂曲目时传。",
            },
            "tempo_scale": {
                "type": "number",
                "description": "速度缩放因子。1.0=原速（默认），0.75=慢25%，0.5=半速，2.0=倍速。后端入队时 time_ms/hold_ms 除以此值实现变速。",
            },
        },
        "required": [],
    },
}

PIANO_STREAM_PUSH_SCHEMA = {
    "name": "piano_stream_push",
    "description": "追加一段到手指队列（phrase模式）。推荐用 phrase_index 模式（piano_parse 已缓存 events，这里只传 index + personality）。也可直接传 events（旧模式）。tempo_scale 需与 seed 时一致。",
    "parameters": {
        "type": "object",
        "properties": {
            "phrase_index": {
                "type": "integer",
                "description": "乐句索引（0~total_phrases-1）。推荐用法：从内存缓存取 events，不用重写。必须先调过 piano_parse。",
            },
            "events": {
                "type": "array",
                "description": "音符事件列表（绝对时间）。旧模式直接传 events。新模式用 phrase_index 替代。",
            },
            "personality": {
                "type": "object",
                "description": "诠释参数，同 piano_stream_seed 的 personality",
                "properties": {
                    "phrase_end_ritard": {"type": "number"},
                    "left_hand_lag_ms": {"type": "integer"},
                    "velvet_touch_bias": {"type": "integer"},
                    "subito_intimacy": {"type": "number"},
                    "hesitation_on_sixth_ms": {"type": "integer"},
                    "pedal_extend_ms": {"type": "integer"},
                    "velocity_jitter": {"type": "integer"},
                    "timing_jitter_ms": {"type": "integer"},
                },
            },
            "interpretation_map": {
                "type": "object",
                "description": "可选。乐句级诠释图谱，同 piano_stream_seed。",
            },
            "tempo_scale": {
                "type": "number",
                "description": "速度缩放因子，需与 seed 时的值一致。默认 1.0。",
            },
        },
        "required": [],
    },
}

PIANO_STREAM_CLOSE_SCHEMA = {
    "name": "piano_stream_close",
    "description": "收尾关闭流。所有段都推完后调用。",
    "parameters": {"type": "object", "properties": {}},
}


# ── Handler 函数（必须返回 str—DeepSeek 不接受 dict）──

def _handle_stop(args, **kwargs) -> str:
    return json.dumps(stop(), ensure_ascii=False)

def _handle_pause(args, **kwargs) -> str:
    return json.dumps(pause(), ensure_ascii=False)

def _handle_status(args, **kwargs) -> str:
    return json.dumps(status(), ensure_ascii=False)

def _handle_parse(args, **kwargs) -> str:
    return json.dumps(parse_section(args.get("midi_path", "")), ensure_ascii=False)

def _handle_stream_seed(args, **kwargs) -> str:
    return json.dumps(push_seed(args.get("events"), args.get("personality"), args.get("interpretation_map"), args.get("phrase_index"), args.get("tempo_scale", 1.0)), ensure_ascii=False)

def _handle_stream_push(args, **kwargs) -> str:
    return json.dumps(push_phrase(args.get("events"), args.get("personality"), args.get("interpretation_map"), args.get("phrase_index"), args.get("tempo_scale", 1.0)), ensure_ascii=False)

def _handle_stream_close(args, **kwargs) -> str:
    return json.dumps(close_stream(), ensure_ascii=False)


# ── 插件入口 ──

from pathlib import Path as _Path

_SKILL_MD_PATH = _Path(__file__).parent / "SKILL.md"

def register(ctx):
    if hasattr(ctx, "get_config"):
        configure(ctx.get_config("server_url"), ctx.get_config("music_root"))
    ctx.register_tool(name="piano_stop", toolset="piano-room",
        schema=PIANO_STOP_SCHEMA, handler=_handle_stop, emoji="🛑")
    ctx.register_tool(name="piano_pause", toolset="piano-room",
        schema=PIANO_PAUSE_SCHEMA, handler=_handle_pause, emoji="⏸")
    ctx.register_tool(name="piano_status", toolset="piano-room",
        schema=PIANO_STATUS_SCHEMA, handler=_handle_status, emoji="📊")
    ctx.register_tool(name="piano_parse", toolset="piano-room",
        schema=PIANO_PARSE_SCHEMA, handler=_handle_parse, emoji="📜")
    ctx.register_tool(name="piano_stream_seed", toolset="piano-room",
        schema=PIANO_STREAM_SEED_SCHEMA, handler=_handle_stream_seed, emoji="🎯")
    ctx.register_tool(name="piano_stream_push", toolset="piano-room",
        schema=PIANO_STREAM_PUSH_SCHEMA, handler=_handle_stream_push, emoji="📦")
    ctx.register_tool(name="piano_stream_close", toolset="piano-room",
        schema=PIANO_STREAM_CLOSE_SCHEMA, handler=_handle_stream_close, emoji="🔚")
    # 注册 bundled skill，可通过 /skill piano-room:piano-room 加载
    if _SKILL_MD_PATH.exists():
        ctx.register_skill(
            name="piano-room",
            path=_SKILL_MD_PATH,
            description="露娜钢琴房 — 逐乐句流式演奏指南。规定了如何使用 piano_stream_seed/push/close 工具实现真流式演奏。",
        )
