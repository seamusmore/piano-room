"""Run from the repository root with the server and plugin dependencies installed."""

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import mido
from aiohttp.test_utils import TestClient, TestServer

import plugin
from plugin.scripts import controller

# server.py uses sibling imports when run as a script.
with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "server"), *sys.path]):
    from server import PianoServer


class InstallationTests(unittest.TestCase):
    def tearDown(self):
        controller.configure()
        controller._last_parsed_phrases = None

    def test_defaults_and_registration(self):
        ctx = Mock()
        ctx.get_config.return_value = None
        plugin.register(ctx)
        self.assertEqual(controller.API_BASE, "http://127.0.0.1:8768/api")
        self.assertEqual(controller.PIANO_DIR, "/mnt/piano-room")
        self.assertEqual(ctx.register_tool.call_count, 7)
        ctx.register_skill.assert_called_once()
        self.assertTrue(ctx.register_skill.call_args.kwargs["path"].is_file())

    def test_hermes_local_file_and_cached_push(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = {"server_url": "https://example.org/room/api/", "music_root": directory}
            ctx = Mock()
            ctx.get_config.side_effect = settings.get
            plugin.register(ctx)
            handlers = {c.kwargs["name"]: c.kwargs["handler"] for c in ctx.register_tool.call_args_list}
            score = Path(directory) / "presets" / "probe.mid"
            score.parent.mkdir()
            # A single isolated key press for timing checks. Never sent to a player.
            midi = mido.MidiFile(ticks_per_beat=480)
            track = midi.add_track()
            track.append(mido.Message("program_change", program=0))
            track.append(mido.Message("note_on", note=60, velocity=1))
            track.append(mido.Message("note_off", note=60, time=480))
            midi.save(score)
            before = sys.path.copy()
            with patch("urllib.request.urlopen") as network:
                parsed = json.loads(handlers["piano_parse"]({"midi_path": "presets/probe.mid"}))
                network.assert_not_called()
            self.assertEqual(before, sys.path)
            self.assertEqual(parsed["total_phrases"], 1)
            events = parsed["phrases"][0]["events"]
            self.assertEqual(events[0]["hold_ms"], 500)
            self.assertEqual(controller.API_BASE, "https://example.org/room/api")
            with patch.object(controller, "_post", return_value={}) as post:
                args = {"phrase_index": 0, "personality": {"pedal_extend_ms": 30}}
                handlers["piano_stream_seed"](args)
                handlers["piano_stream_push"](args)
                seed, push = post.call_args_list
                self.assertEqual(seed.args[1]["seed_phrase"], events)
                self.assertEqual(push.args[1]["events"], events)
                self.assertEqual(push.args[1]["personality_params"], args["personality"])

    def test_invalid_settings(self):
        with self.assertRaises(ValueError):
            controller.configure("file:///tmp")
        with self.assertRaises(ValueError):
            controller.configure(music_root="relative/path")


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_health_and_browser_connection(self):
        async with TestClient(TestServer(PianoServer().build_app())) as client:
            controller.configure(str(client.make_url("/")))
            self.addCleanup(controller.configure)
            self.assertEqual(await (await client.get("/api/health")).json(), {"ok": True})
            self.assertEqual((await client.get("/")).status, 200)
            self.assertFalse((await asyncio.to_thread(controller.status))["ws_connected"])
            async with client.session.ws_connect(client.make_url("/ws")):
                self.assertTrue((await asyncio.to_thread(controller.status))["ws_connected"])
