"""The web server, without a browser: accounts and roles, whole runs with simulated boards, Stop and Kill, a
server restart during a run, the board check, ROOT conversion, data files, the configuration, and the page.

Every test has its own settings, accounts and folders in .test_tmp/web/<test>.
"""

import asyncio
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unittest

import numpy as np
from aiohttp.test_utils import TestClient, TestServer

from vx27webdaq.core import config as C
from vx27webdaq.core import rawdata as R
from vx27webdaq.web import runs as runs_module
from vx27webdaq.web.accounts import AccountError, Accounts, check_password, hash_password
from vx27webdaq.web.boardcheck import flatten
from vx27webdaq.web.files import board_lines, envelope, event_summary, measure
from vx27webdaq.web.settings import PROJECT, ServerSettings, save_settings
from vx27webdaq.web.station import Station

TMP = os.environ.get("VX27WEBDAQ_TEST_TMP", os.path.join(os.path.dirname(__file__), "..", ".test_tmp"))
STATIC = PROJECT / "src" / "vx27webdaq" / "web" / "static"
CHANGE = {"X-VX27": "1"}
NOTE = "Cs-137 源 at 10 cm\nHV 1450 V"
PASSWORD = "correct horse 42"


class ViewTests(unittest.TestCase):
    def test_envelope(self):
        s = np.full(32042, 8500, dtype=np.uint16)
        s[12345] = 9000
        e = envelope(s, 0, None, 400)
        self.assertEqual(e["mode"], "envelope")
        self.assertIn(9000, e["y"])
        r = envelope(s, 12300, 12400, 400)
        self.assertEqual((r["mode"], r["x0"], len(r["y"]), r["y"][45]), ("raw", 12300, 100, 9000))

    def test_measure_uses_the_sample_time(self):
        s = np.full(100, 100, dtype=np.uint16)
        s[30], s[31] = 50, 75
        m = measure(s, 25, 40, 100.0, 8.0)
        self.assertEqual((m["n"], m["min"], m["peak"], m["peak_at"]), (15, 50, -50.0, 30))
        self.assertAlmostEqual(m["area"], (-50 - 25) * 8.0)             # ADC x 8 ns per sample (V2740)

    def test_lines(self):
        cfg = C.default_config()
        cfg.trigger.setup = "self"
        b = cfg.boards[1]                                              # a V2730
        b.channels[2].positive, b.channels[2].threshold = True, 40
        info = board_lines(cfg, b)
        self.assertEqual((info["sample_ns"], info["adc_max"], info["record_length"]), (2.0, 16383, b.record_length))
        self.assertEqual(info["lines"][2], {"trigger_at": b.pre_trigger, "threshold": 40, "threshold_used": True})
        self.assertEqual(info["lines"][0]["threshold"], -100)
        cfg.trigger.setup = "external"
        self.assertFalse(board_lines(cfg, b)["lines"][0]["threshold_used"])

    def test_summary(self):
        w = np.full((2, 64), 1000, dtype=np.uint16)
        w[1, 30] = 600
        ev = R.ScopeEvent(0, 0, 0, 0, False, 0b101, [0, 2], w)
        s = event_summary([ev], 4)
        self.assertEqual((s["baseline"][0], s["noise"][0], s["peak"][2], s["baseline"][1]), (1000.0, 0.0, -400.0, None))

    def test_flatten(self):
        tree = {"par": {"modelname": {"value": "V2740", "accessmode": "READ_ONLY"}},
                "ch": {"0": {"par": {"chenable": {"value": "True", "allowedvalues": ["True", "False"]}}}}}
        rows = flatten(tree)
        self.assertEqual([r["path"] for r in rows], ["/par/modelname", "/ch/0/par/chenable"])
        self.assertEqual(rows[1]["allowedvalues"], "True, False")


class RenameTests(unittest.TestCase):
    def test_old_folders_move(self):
        """After the rename (ALAB DAQ -> Vx27webDAQ): the settings and state folders of the old name move to the
        new one, and a saved CAEN library folder of the old build becomes this build's own."""
        from vx27webdaq.web.settings import load_settings, state_dir
        root = os.path.abspath(os.path.join(TMP, "web", "rename"))
        shutil.rmtree(root, ignore_errors=True)
        old_cfg, old_state = os.path.join(root, "config", "alab_daq"), os.path.join(root, "state", "alab_daq")
        os.makedirs(old_cfg)
        os.makedirs(old_state)
        with open(os.path.join(old_cfg, "web.json"), "w", encoding="utf-8") as f:
            json.dump({"caen_lib_dir": "/opt/ALAB_DAQ_WEB/caen/lib", "runs_dir": "/somewhere", "refresh_ms": 300}, f)
        with open(os.path.join(old_state, "accounts.json"), "w", encoding="utf-8") as f:
            f.write("{}")
        env = {k: os.environ.get(k) for k in ("XDG_CONFIG_HOME", "XDG_STATE_HOME")}
        os.environ["XDG_CONFIG_HOME"], os.environ["XDG_STATE_HOME"] = os.path.join(root, "config"), os.path.join(root, "state")
        try:
            s = load_settings()
            self.assertEqual((s.runs_dir, s.refresh_ms), ("/somewhere", 300))         # kept
            self.assertEqual(s.caen_lib_dir, ServerSettings().caen_lib_dir)          # the old build's: not kept
            self.assertTrue(os.path.isfile(os.path.join(root, "config", "vx27webdaq", "web.json")))
            self.assertEqual(str(state_dir()), os.path.join(root, "state", "vx27webdaq"))
            self.assertTrue(os.path.isfile(os.path.join(root, "state", "vx27webdaq", "accounts.json")))
            self.assertFalse(os.path.exists(old_cfg) or os.path.exists(old_state))
        finally:
            for k, v in env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


class AccountTests(unittest.TestCase):
    def test_accounts(self):
        d = os.path.join(TMP, "web", "accounts")
        shutil.rmtree(d, ignore_errors=True)
        h = hash_password("secret-pass")
        self.assertTrue(check_password("secret-pass", h))
        self.assertFalse(check_password("secret-pas", h))
        acc = Accounts(os.path.join(d, "users.json"))
        acc.add("Alice", "long enough 1", "operator")
        self.assertEqual(acc.role("alice"), "operator")
        with self.assertRaises(AccountError):
            acc.add("alice", "long enough 2", "viewer")
        with self.assertRaises(AccountError):
            acc.add("bob", "short", "viewer")


class WebTestCase(unittest.IsolatedAsyncioTestCase):
    """A server of its own for every test, with simulated boards."""

    convert_to_root = False
    duration = 3
    options = "--rate 30 --seed 3"

    async def asyncSetUp(self):
        self.root = os.path.abspath(os.path.join(TMP, "web", self.id().rsplit(".", 1)[-1]))
        shutil.rmtree(self.root, ignore_errors=True)
        os.makedirs(os.path.join(self.root, "data"))
        self._env = {k: os.environ.get(k) for k in ("XDG_CONFIG_HOME", "XDG_STATE_HOME")}
        os.environ["XDG_CONFIG_HOME"] = os.path.join(self.root, "config")
        os.environ["XDG_STATE_HOME"] = os.path.join(self.root, "state")
        cfg = C.default_config()
        cfg.run.duration_s = self.duration
        cfg.run.data_dir = os.path.join(self.root, "data")
        cfg.trigger.setup = "self"
        for b in cfg.boards:
            b.record_length, b.pre_trigger = (64, 16) if "2740" in b.model else (256, 64)
            for c, ch in enumerate(b.channels):
                ch.enabled = c < 4
        self.conf = os.path.join(self.root, "test.json")
        C.save_config(cfg, self.conf, note="")
        save_settings(ServerSettings(config_file=self.conf, use_simulator=True, simulator_options=self.options,
                                     runs_dir=os.path.join(self.root, "runs"), refresh_ms=200,
                                     convert_to_root=self.convert_to_root, caen_lib_dir=os.path.join(self.root, "nolib")))
        self.client = await self.start_server()
        acc = self.station.accounts
        acc.add("admin1", PASSWORD, "admin")
        acc.add("oper1", PASSWORD, "operator")
        acc.add("view1", PASSWORD, "viewer")

    async def start_server(self):
        from vx27webdaq.web.server import create_app
        self.station = Station()
        client = TestClient(TestServer(create_app(self.station)))
        await client.start_server()
        return client

    async def asyncTearDown(self):
        await self.client.close()
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    async def login(self, name, password=PASSWORD, client=None):
        r = await (client or self.client).post("/api/login", json={"name": name, "password": password}, headers=CHANGE)
        self.assertEqual(r.status, 200, await r.text())

    async def wait(self, condition, timeout_s, what="it"):
        end = time.time() + timeout_s
        while time.time() < end:
            if await condition():
                return
            await asyncio.sleep(0.1)
        self.fail(f"{what} did not happen within {timeout_s} s")

    async def run_state(self):
        return (await (await self.client.get("/api/state")).json())["run"]

    async def start_run(self, note=None):
        r = await self.client.post("/api/run/start", json={"note": note} if note is not None else {}, headers=CHANGE)
        self.assertEqual(r.status, 200, await r.text())
        return (await r.json())["run_dir"]

    async def ended(self):
        return not (await self.run_state())["active"]


class RoleTests(WebTestCase):
    async def test_roles(self):
        r = await self.client.get("/api/state")
        self.assertEqual(r.status, 200)                                 # guests may look
        r = await self.client.post("/api/run/start", json={}, headers=CHANGE)
        self.assertEqual(r.status, 401)
        await self.login("view1")
        self.assertEqual((await self.client.post("/api/run/start", json={}, headers=CHANGE)).status, 403)
        self.assertEqual((await self.client.post("/api/boards/check", headers=CHANGE)).status, 403)
        self.assertEqual((await self.client.post("/api/boards/apply", headers=CHANGE)).status, 403)
        self.assertEqual((await self.client.get("/api/users")).status, 403)
        await self.login("oper1")
        self.assertEqual((await self.client.get("/api/run/preview")).status, 200)
        self.assertEqual((await self.client.get("/api/users")).status, 403)
        await self.login("admin1")
        self.assertEqual((await self.client.get("/api/users")).status, 200)

    async def test_page_header_and_host(self):
        await self.login("oper1")
        r = await self.client.post("/api/run/start", json={})            # no X-VX27 header: not from the page
        self.assertEqual(r.status, 403)
        r = await self.client.get("/api/state", headers={"Host": "evil.example:80"})
        self.assertEqual(r.status, 403)


class RunTests(WebTestCase):
    convert_to_root = True
    duration = 6                # time for the live checks and the commands during the run

    async def test_whole_run(self):
        await self.login("oper1")
        p = await (await self.client.get("/api/run/preview")).json()
        self.assertEqual((p["errors"], p["boards"], p["simulator"]), ([], 2, True))
        sim_dir = os.path.join(self.root, "data", "simulated")    # simulated data: DATA_FOLDER/simulated/
        self.assertEqual((p["data_folder"], p["run_name"]), (sim_dir, "run00001"))
        run_dir = await self.start_run(NOTE)
        self.assertTrue(os.path.isfile(os.path.join(run_dir, "config.json")))
        r = await self.client.post("/api/run/start", json={}, headers=CHANGE)
        self.assertEqual(r.status, 409)                                  # one run at a time

        async def live():
            v = await (await self.client.get("/api/live/waveforms", params={"board": "b1", "channels": "0-3"})).json()
            return v.get("channels") and v["channels"][0].get("present")
        await self.wait(live, 15, "live waveforms of b1")
        v = await (await self.client.get("/api/live/waveforms", params={"board": "b1", "channels": "0-5", "m0": "10", "m1": "40"})).json()
        self.assertEqual((v["settings"]["sample_ns"], v["settings"]["adc_max"], v["n_channels"]), (2.0, 16383, 32))
        self.assertEqual(len(v["channels"]), 6)
        self.assertEqual(v["channels"][1]["nsamps"], 256)
        self.assertEqual(v["channels"][1]["measure"]["n"], 30)
        self.assertIn("first", v["channels"][1]["measure"])            # the values at the edges of the range
        self.assertAlmostEqual(v["settings"]["mv_per_adc"], 2000 / 16384)
        full = await (await self.client.get("/api/live/waveforms", params={"board": "b1", "channels": "0", "full": "1", "bins": "16"})).json()
        self.assertEqual((full["channels"][0]["data"]["mode"], len(full["channels"][0]["data"]["y"])), ("raw", 256))   # every sample
        self.assertFalse(v["channels"][5]["present"])                    # not read out
        same = await (await self.client.get("/api/live/waveforms", params={"board": "b1", "since": v["seq"]})).json()
        self.assertTrue(same.get("same") or same.get("seq") != v["seq"])
        ov = await (await self.client.get("/api/live/overview")).json()
        self.assertEqual([b["name"] for b in ov["boards"]], ["b0", "b1"])
        # commands during the run: a Force trigger (each board triggers by itself: to both), a threshold
        async def running():
            return (await self.run_state()).get("phase") == "running"
        await self.wait(running, 15, "the boards running")
        r = await self.client.post("/api/run/control", json={"cmd": "swtrigger"}, headers=CHANGE)
        self.assertEqual((r.status, (await r.json())["boards"]), (200, ["b0", "b1"]))
        r = await self.client.post("/api/run/control", json={"cmd": "set", "board": "b1", "channel": 2, "what": "threshold",
                                                           "value": -150, "keep": True}, headers=CHANGE)
        res = await r.json()
        self.assertEqual((r.status, res["ok"], res["value"], res["kept"]), (200, True, "-150", True))
        self.assertEqual(self.station.cfg.board("b1").channels[2].threshold, 150)        # kept for the next runs
        r = await self.client.post("/api/run/control", json={"cmd": "set", "board": "b1", "channel": 99, "what": "threshold",
                                                           "value": 150}, headers=CHANGE)
        self.assertEqual(r.status, 400)
        r = await self.client.post("/api/boards/param", json={"board": "b0", "action": "get", "path": "/par/ModelName"}, headers=CHANGE)
        self.assertEqual(r.status, 409)                                  # not during a run
        # the combined view: one moment of both boards (the DAQ's matched set)
        async def matched():
            c = await (await self.client.get("/api/live/combined", params={"traces": "b0:0,b1:1,b1:2"})).json()
            return c.get("matched")
        await self.wait(matched, 15, "a matched live set")
        c = await (await self.client.get("/api/live/combined", params={"traces": "b0:0,b1:1", "y": "adc", "align": "timestamp"})).json()
        self.assertTrue(c["same_ids"] and c["chained"])
        self.assertEqual([(b["name"], b["sample_ns"]) for b in c["boards"]], [("b0", 8.0), ("b1", 2.0)])
        self.assertEqual([x["name"] for x in c["available"]], ["b0", "b1"])
        self.assertEqual(c["range_ns"], [-128.0, 384.0])
        many = [f"b0:{k}" for k in range(64)]                            # 64 traces in one plot, not 65
        r = await self.client.get("/api/live/combined", params={"traces": ",".join(many)})
        self.assertEqual(r.status, 200, await r.text())
        for bad in ("b0:0,../x:1", "b0:64", ",".join(many + ["b1:0"])):
            r = await self.client.get("/api/live/combined", params={"traces": bad})
            self.assertEqual(r.status, 400, bad)
        r = await self.client.get("/api/live/combined", params={"traces": "b0:0", "y": "volts"})
        self.assertEqual(r.status, 400)
        await self.wait(self.ended, 30, "the end of the run")
        run = await self.run_state()
        last = run["last"]
        self.assertEqual(last["phase"], "finished", last)
        self.assertEqual(last["matching"], {"applies": False, "why": "each board triggers by itself"})
        hk = await (await self.client.get("/api/live/hk")).json()
        self.assertEqual([b["name"] for b in hk["boards"]], ["b0", "b1"])
        self.assertGreaterEqual(hk["boards"][1]["rows"], 2)                # the start and the end of the run
        self.assertIn("temp_core", hk["boards"][1]["columns"])
        self.assertGreater(hk["boards"][0]["monitors"]["temp_core"], 40)
        with open(os.path.join(run_dir, "run.json"), encoding="utf-8") as f:
            summary = json.load(f)
        self.assertEqual((summary["phase"], summary["note"], summary["started_by"]), ("finished", NOTE, "oper1"))
        self.assertEqual([b["ended"] for b in summary["boards"]], ["stop record", "stop record"])
        files = summary["data_files"]
        self.assertEqual(len(files), 2)
        for path in files:
            self.assertEqual(os.path.dirname(path), sim_dir)              # on the NAS, apart from the real runs
            with open(os.path.splitext(path)[0] + ".json", encoding="utf-8") as f:
                side = json.load(f)
            self.assertEqual(side["note"], NOTE)
            self.assertIn("ended", side)
        # the ROOT conversion after the run
        async def converted():
            return all(os.path.exists(p[:-4] + ".root") for p in files) and not self.station.converter.busy()
        await self.wait(converted, 60, "the ROOT files")
        with open(os.path.join(run_dir, "run.json"), encoding="utf-8") as f:
            self.assertEqual({v["status"] for v in json.load(f)["root_files"].values()}, {"ok"})
        # the data files on the page
        fh = await (await self.client.get("/api/files/hk", params={"path": files[1]})).json()
        self.assertEqual((fh["board"], fh["rows"] >= 2), ("b1", True))   # the housekeeping of a data file's board
        info = await (await self.client.get("/api/files/info", params={"path": files[0]})).json()
        self.assertEqual((info["kind"], info["settings"]["board"], info["settings"]["note"]), ("raw", "b0", NOTE))
        w = await (await self.client.get("/api/files/waveforms", params={"path": files[0], "event": 2, "channels": "0,3"})).json()
        self.assertEqual([c["ch"] for c in w["channels"]], [0, 3])
        self.assertEqual(w["channels"][0]["nsamps"], 64)
        root = files[1][:-4] + ".root"
        wr = await (await self.client.get("/api/files/waveforms", params={"path": root, "event": 2, "channels": "1"})).json()
        wraw = await (await self.client.get("/api/files/waveforms", params={"path": files[1], "event": 2, "channels": "1"})).json()
        self.assertEqual(wr["channels"][0]["data"]["y"], wraw["channels"][0]["data"]["y"])     # ROOT = raw
        ov = await (await self.client.get("/api/files/overview", params={"path": root})).json()
        self.assertEqual(ov["boards"][0]["channels"], 32)
        built = os.path.join(os.path.dirname(files[0]), "run00001_built.root")      # every board per trigger
        async def built_ready():
            return os.path.exists(built) and not self.station.converter.busy()
        await self.wait(built_ready, 60, "the event-built ROOT file")
        with open(os.path.join(run_dir, "run.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["built"]["status"], "ok")      # its own key, not among the data files
        r = await self.client.get("/api/files/info", params={"path": built})
        self.assertEqual(r.status, 400)                                  # not one board's file
        ex = await self.client.get("/api/files/export", params={"path": files[1], "first": 1, "count": 2, "channels": "0,1"})
        text = await ex.text()
        self.assertEqual(ex.status, 200, text)
        self.assertIn("attachment", ex.headers["Content-Disposition"])
        self.assertIn("Event number: 2", text)
        self.assertIn("Channels: 0 1", text)
        self.assertEqual(text.count("Event number:"), 2)
        cr = await (await self.client.get("/api/files/combined", params={"path": root, "event": 2, "traces": "b0:0,b1:1"})).json()
        self.assertTrue(cr["matched"])                                  # ROOT files pair by trigger ID too
        self.assertEqual(len({b["trigger_id"] for b in cr["boards"]}), 1)
        self.assertEqual(info["enabled"][:5], [True, True, True, True, False])
        r = await self.client.get("/api/files/info", params={"path": "/etc/passwd"})
        self.assertEqual(r.status, 403)                                  # only the data folders
        r = await self.client.post("/api/root/convert", json={"path": files[0]}, headers=CHANGE)
        self.assertEqual(r.status, 409)                                  # never over an existing ROOT file
        self.assertEqual(last["changes"][0]["path"], "/ch/2/par/TriggerThr")
        # the manual controller, now that no run is going
        r = await self.client.post("/api/boards/param", json={"board": "b1", "action": "get", "path": "/par/ModelName"}, headers=CHANGE)
        res = await r.json()
        self.assertEqual((r.status, res["ok"], res["value"]), (200, True, "V2730"))
        r = await self.client.post("/api/boards/param", json={"board": "b1", "action": "set", "path": "/par/TrgOutMode", "value": "Busy"}, headers=CHANGE)
        self.assertEqual((await r.json())["value"], "Busy")
        r = await self.client.post("/api/boards/param", json={"board": "b1", "action": "set", "path": "/par/TrgOutMode", "value": "Nonsense"}, headers=CHANGE)
        self.assertFalse((await r.json())["ok"])                       # the board refuses it
        r = await self.client.post("/api/boards/param", json={"board": "b1", "action": "cmd", "path": "Reset"}, headers=CHANGE)
        self.assertTrue((await r.json())["ok"])
        for bad in ({"board": "b1", "action": "get", "path": "/etc/passwd"}, {"board": "b1", "action": "cmd", "path": "a;b"},
                    {"board": "zz", "action": "get", "path": "/par/X"}):
            r = await self.client.post("/api/boards/param", json=bad, headers=CHANGE)
            self.assertIn(r.status, (400, 409), bad)

    async def test_refused_configuration(self):
        await self.login("oper1")
        cfg = (await (await self.client.get("/api/config")).json())["config"]
        cfg["boards"][0]["uri"] = "nonsense"
        r = await self.client.put("/api/config", json={"config": cfg}, headers=CHANGE)
        payload = await r.json()
        self.assertIn("boards[0].uri", {p["where"] for p in payload["problems"] if p["level"] == "error"})
        r = await self.client.post("/api/run/start", json={}, headers=CHANGE)
        self.assertEqual(r.status, 409)
        r = await self.client.put("/api/config", json={"config": {"boards": "x"}}, headers=CHANGE)
        self.assertEqual(r.status, 400)


class SequenceTests(WebTestCase):
    duration = 1

    async def test_scan(self):
        """A scan of the threshold over two values, one run each: two runs one after the other, each with its own
        configuration and note; the configuration being edited stays as it was."""
        await self.login("oper1")
        spec = {"kind": "scan", "target": "threshold", "board": "b1", "values": "40, 90", "runs_per_value": 1, "duration_s": 1}
        r = await self.client.post("/api/sequence/plan", json=spec, headers=CHANGE)
        self.assertEqual((await r.json())["labels"], ["threshold = 40 on b1", "threshold = 90 on b1"])
        r = await self.client.post("/api/sequence/plan", json={**spec, "duration_s": 0}, headers=CHANGE)
        self.assertEqual(r.status, 400)                                  # a sequence's runs must end by themselves
        r = await self.client.post("/api/sequence/start", json=spec, headers=CHANGE)
        self.assertEqual(r.status, 200, await r.text())
        r = await self.client.post("/api/sequence/start", json=spec, headers=CHANGE)
        self.assertEqual(r.status, 409)                                  # one at a time
        async def done():
            s = self.station.sequence.view()
            return s and s["state"] != "running"
        await self.wait(done, 60, "the end of the sequence")
        s = self.station.sequence.view()
        self.assertEqual((s["state"], [x["phase"] for x in s["runs"]]), ("finished", ["finished", "finished"]))
        for run, thr in zip(s["runs"], (40, 90)):
            cfg, note = C.load_config(os.path.join(run["run_dir"], "config.json"))
            self.assertEqual(cfg.boards[1].channels[0].threshold, thr)
            self.assertIn(f"threshold = {thr} on b1", note)
            self.assertEqual(cfg.run.duration_s, 1)
        self.assertEqual(self.station.cfg.boards[1].channels[0].threshold, 100)    # the draft: unchanged
        self.assertEqual(len({x["run_dir"] for x in s["runs"]}), 2)
        self.assertEqual([x["run_name"] for x in s["runs"]], ["run00001", "run00002"])    # numbered in DATA/simulated
        # stop: the run going and the sequence
        r = await self.client.post("/api/sequence/start", json={"kind": "repeat", "count": 3, "duration_s": 30}, headers=CHANGE)
        self.assertEqual(r.status, 200)
        async def running():
            return (await self.run_state()).get("phase") == "running"
        await self.wait(running, 15, "the first run of the repeat")
        r = await self.client.post("/api/run/stop", json={}, headers=CHANGE)
        self.assertEqual(r.status, 200)
        await self.wait(self.ended, 30, "the end of the run")
        self.assertTrue(self.station.sequence.view()["state"].startswith("stopped by oper1"))
        self.assertEqual(len(self.station.sequence.view()["runs"]), 1)


class StopTests(WebTestCase):
    duration = 0

    async def test_stop(self):
        await self.login("oper1")
        run_dir = await self.start_run()

        async def running():
            return (await self.run_state()).get("phase") == "running"
        await self.wait(running, 15, "the run to go")
        await asyncio.sleep(1)
        r = await self.client.post("/api/run/stop", headers=CHANGE)
        self.assertEqual(r.status, 200, await r.text())
        await self.wait(self.ended, 30, "the end after Stop")
        last = (await self.run_state())["last"]
        self.assertEqual((last["phase"], last["stop_reason"]), ("finished", "Stop (SIGTERM)"))
        with open(os.path.join(run_dir, "run.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["stopped_by"], "oper1")


class KillTests(WebTestCase):
    duration = 0
    options = "--rate 30 --fail nostop:b1"

    async def test_kill(self):
        old = runs_module.KILL_AFTER_S
        runs_module.KILL_AFTER_S = 0.5
        try:
            await self.login("oper1")
            await self.start_run()

            async def running():
                return (await self.run_state()).get("phase") == "running"
            await self.wait(running, 15, "the run to go")
            r = await self.client.post("/api/run/kill", headers=CHANGE)
            self.assertEqual(r.status, 409)                              # only after Stop
            await self.client.post("/api/run/stop", headers=CHANGE)
            await asyncio.sleep(1)                                       # b1 sends no stop record: the DAQ waits
            r = await self.client.post("/api/run/kill", headers=CHANGE)
            self.assertEqual(r.status, 200, await r.text())
            await self.wait(self.ended, 20, "the end after Kill")
            last = (await self.run_state())["last"]
            self.assertEqual(last["phase"], "failed")
            self.assertEqual(last["killed_by"], "oper1")
        finally:
            runs_module.KILL_AFTER_S = old


class RestartTests(WebTestCase):
    duration = 6

    async def test_restart_during_a_run(self):
        """The server stops during a run: the run goes on, and the next server follows it to its end."""
        await self.login("oper1")
        run_dir = await self.start_run("before the restart")

        async def running():
            return (await self.run_state()).get("phase") == "running"
        await self.wait(running, 15, "the run to go")
        await self.client.close()
        self.client = await self.start_server()
        self.assertTrue(self.station.runs.active is not None and self.station.runs.active.reattached)
        await self.wait(self.ended, 40, "the end of the run under the new server")
        with open(os.path.join(run_dir, "run.json"), encoding="utf-8") as f:
            summary = json.load(f)
        self.assertEqual((summary["phase"], summary["note"]), ("finished", "before the restart"))


class BoardCheckTests(WebTestCase):
    async def test_check_boards(self):
        await self.login("oper1")
        r = await self.client.post("/api/boards/check", headers=CHANGE)
        self.assertEqual(r.status, 200, await r.text())

        async def checked():
            b = (await (await self.client.get("/api/state")).json())["boards"]
            return not b["running"] and b["checked_at"]
        await self.wait(checked, 30, "the board check")
        b = (await (await self.client.get("/api/state")).json())["boards"]
        self.assertTrue(b["simulator"])
        facts = {x["name"]: x["facts"] for x in b["results"]}
        self.assertEqual((facts["b0"]["model"], facts["b0"]["channels"], facts["b1"]["adc_bits"]), ("V2740", 64, 14))
        tree = await (await self.client.get("/api/boards/tree", params={"name": "b1"})).json()
        paths = {row["path"] for row in tree["rows"]}
        self.assertIn("/par/recordlengths", paths)
        self.assertIn("/ch/31/par/dcoffset", paths)
        self.assertEqual((await self.client.get("/api/boards/tree", params={"name": "zz"})).status, 404)
        # not during a run
        await self.start_run()
        r = await self.client.post("/api/boards/check", headers=CHANGE)
        self.assertEqual(r.status, 409)
        await self.wait(self.ended, 30, "the end of the run")

    async def test_facts_only_at_the_address_checked(self):
        """What Check boards found counts in the configuration check only while the board keeps the address it was
        checked at: moved to another address (e.g. from Ethernet to USB) it may be another board."""
        bc, cfg = self.station.boards, self.station.cfg
        bc.simulator = False
        bc.results = {"b0": {"ok": True, "uri": cfg.boards[0].uri, "facts": {"model": "V2745", "serial": "7"}}}
        self.assertEqual(bc.facts(), {"b0": {"model": "V2745", "serial": "7"}})
        self.assertIn("boards[0].model", {p.where for p in self.station.check(cfg, bc.facts())})
        cfg.boards[0].uri = "dig2://caen.internal/usb/16218"
        self.assertEqual(bc.facts(), {})
        self.assertNotIn("boards[0].model", {p.where for p in self.station.check(cfg, bc.facts())})

    async def test_send_to_boards(self):
        """Send to boards: every board switched on is reset and gets the configuration being edited, now; a board
        that refuses a parameter says which; not during a run, and a run does not start while it goes."""
        await self.login("oper1")
        r = await self.client.post("/api/boards/apply", headers=CHANGE)
        self.assertEqual(r.status, 200, await r.text())
        res = await r.json()
        self.assertTrue(res["simulator"])
        got = {b["name"]: b for b in res["results"]}
        self.assertEqual(sorted(got), ["b0", "b1"])
        self.assertTrue(all(b["ok"] and b["sent"] > 5 and not b["warnings"] for b in got.values()), got)
        self.assertEqual([(got[n]["record_length"], got[n]["pre_trigger"]) for n in ("b0", "b1")], [(64, 16), (256, 64)])
        self.assertEqual(self.station.activity_log[-1]["action"], "sent the configuration to the boards")
        S = (await (await self.client.get("/api/state")).json())["boards"]["sending"]     # every page saw it go
        self.assertEqual((S["going"], S["by"], [b["state"] for b in S["results"]]), (False, "oper1", ["ok", "ok"]))
        self.assertTrue(all(b["step"] in ("reset", "settings") for b in S["results"]), S)  # the program said how far
        # what the page has now (not the file): b1 off -> only b0; a refused parameter fails that board
        self.station.cfg.board("b1").enabled = False
        self.station.settings.simulator_options = self.options + " --fail param:b0:ChEnable"
        res = await (await self.client.post("/api/boards/apply", headers=CHANGE)).json()
        self.assertEqual([(b["name"], b["ok"]) for b in res["results"]], [("b0", False)])
        self.assertRegex(res["results"][0]["error"], r"refused /ch/[0-9.]+/par/ChEnable")
        self.station.cfg.board("b0").enabled = False
        r = await self.client.post("/api/boards/apply", headers=CHANGE)
        self.assertEqual(r.status, 400)                                  # the configuration has errors
        self.assertIn("every board is switched off", await r.text())
        self.station.cfg.board("b0").enabled = self.station.cfg.board("b1").enabled = True
        self.station.settings.simulator_options = self.options
        # a run does not start while the boards are busy; Send to boards is refused during a run
        self.station.boards.param_busy = True
        r = await self.client.post("/api/run/start", json={}, headers=CHANGE)
        self.assertEqual(r.status, 409)
        self.assertIn("busy", await r.text())
        self.station.boards.param_busy = False
        await self.start_run()
        r = await self.client.post("/api/boards/apply", headers=CHANGE)
        self.assertEqual(r.status, 409)
        await self.wait(self.ended, 30, "the end of the run")

    async def test_real_boards_without_the_library(self):
        """Without the simulator and without CAEN FELib: each board says why, the server stays up."""
        await self.login("admin1")
        r = await self.client.put("/api/settings", json={"changes": {"use_simulator": False}}, headers=CHANGE)
        self.assertEqual(r.status, 200, await r.text())
        await self.client.post("/api/boards/check", headers=CHANGE)

        async def checked():
            b = (await (await self.client.get("/api/state")).json())["boards"]
            return not b["running"] and b["checked_at"]
        await self.wait(checked, 60, "the board check")
        b = (await (await self.client.get("/api/state")).json())["boards"]
        self.assertTrue(all(x["ok"] is False and "CAEN FELib" in x["error"] for x in b["results"]), b["results"])
        settings = await (await self.client.get("/api/settings")).json()
        self.assertEqual(settings["caen_libs"], {"libCAEN_FELib.so": False, "libCAEN_Dig2.so": False})


class ConfigTests(WebTestCase):
    async def test_note_save_open_new(self):
        await self.login("oper1")
        r = await self.client.put("/api/note", json={"note": NOTE}, headers=CHANGE)
        self.assertEqual((await r.json())["note"], NOTE)
        path = os.path.join(self.root, "saved.json")
        r = await self.client.post("/api/config/save", json={"path": path}, headers=CHANGE)
        self.assertEqual(r.status, 200, await r.text())
        cfg, note = C.load_config(path)
        self.assertEqual((note, len(cfg.boards)), (NOTE, 2))
        r = await self.client.post("/api/config/save", json={"path": os.path.join(self.root, "x.conf")}, headers=CHANGE)
        self.assertEqual(r.status, 400)                                  # a configuration is a .json file
        r = await self.client.post("/api/config/new", headers=CHANGE)
        new = await r.json()
        self.assertTrue(new["dirty"])
        self.assertEqual([(b["name"], len(b["channels"])) for b in new["config"]["boards"]],
                         [("vx2730", 16), ("vx2740a", 64), ("vx2740b", 64)])          # the lab's setup
        self.assertEqual(([p["role"] for p in new["plans"]], [b["self_trigger"] for b in new["boards"]]),
                         (["master", "middle", "last"], [True, False, False]))
        r = await self.client.post("/api/config/open", json={"path": path}, headers=CHANGE)
        payload = await r.json()
        self.assertEqual((payload["note"], payload["dirty"], payload["path"]), (NOTE, False, path))
        self.assertEqual(len(payload["plans"]), 2)
        self.assertEqual(payload["plans"][0]["role"], "master")
        # edits survive a server restart (they are kept in the state folder)
        cfg = payload["config"]
        cfg["boards"][0]["record_length"] = 2048
        await self.client.put("/api/config", json={"config": cfg}, headers=CHANGE)
        await self.client.close()
        self.client = await self.start_server()
        self.assertEqual(self.station.cfg.boards[0].record_length, 2048)


class BrowseTests(WebTestCase):
    async def test_simulated_signal_setting(self):
        """The simulated signal (Settings): only the known choices, and a run takes it as --generator."""
        await self.login("oper1")
        r = await self.client.put("/api/settings", json={"changes": {"simulator_pulses": "sawtooth"}}, headers=CHANGE)
        self.assertEqual(r.status, 400)
        r = await self.client.put("/api/settings", json={"changes": {"simulator_pulses": "staircase"}}, headers=CHANGE)
        self.assertEqual(r.status, 200, await r.text())
        self.assertEqual(self.station.settings.sim_options(), self.options + " --generator staircase")
        s = await (await self.client.get("/api/settings")).json()
        self.assertEqual(s["choices"]["simulator_pulses"], ["", "staircase"])

    async def test_default_folder_of_the_choosers(self):
        """Every file chooser opens at the lab's data folder (/NAS/ALAB_DAQ_DATA) when it is there and a data folder;
        else where it did before."""
        await self.login("oper1")
        s = await (await self.client.get("/api/settings")).json()
        self.assertEqual(s["default_folder"], "")                       # no /NAS here
        data = os.path.realpath(os.path.join(self.root, "data"))
        old = C.DEFAULT_DATA_DIR
        C.DEFAULT_DATA_DIR = data                                        # as if the NAS folder were this one
        try:
            s = await (await self.client.get("/api/settings")).json()
            self.assertEqual(s["default_folder"], data)
            b = await (await self.client.get("/api/browse")).json()
            self.assertEqual(b["folder"], data)
            f = await (await self.client.get("/api/files/list")).json()
            self.assertEqual(f["folder"], data)
        finally:
            C.DEFAULT_DATA_DIR = old
        b = await (await self.client.get("/api/browse")).json()
        self.assertEqual(b["folder"], os.path.realpath(self.root))      # the configuration's folder, as before

    async def test_default_configuration_file(self):
        """The configuration file of the settings is not there yet (the NAS default on a new computer): the server
        starts with the lab's setup, and Save writes it there."""
        self.assertEqual(ServerSettings().config_file, "/NAS/ALAB_DAQ_DATA/alab_daq_test.json")
        self.assertEqual(ServerSettings().data_dirs, ["/NAS/ALAB_DAQ_DATA"])
        self.assertEqual(ServerSettings().runs_folder(), "/NAS/ALAB_DAQ_DATA")         # the save folder
        self.assertEqual(ServerSettings(runs_dir="").runs_folder(), "/NAS/ALAB_DAQ_DATA")  # an old saved empty value
        self.assertEqual(ServerSettings(runs_dir="x").runs_folder(), os.path.join(os.path.expanduser("~"), "x"))
        self.assertEqual(C.RunSettings().data_dir, "/NAS/ALAB_DAQ_DATA")
        missing = os.path.join(self.root, "nas", "alab_daq_test.json")
        os.makedirs(os.path.dirname(missing))
        save_settings(ServerSettings(config_file=missing, use_simulator=True, runs_dir=os.path.join(self.root, "runs")))
        if os.path.exists(self.station._draft_file()):
            os.remove(self.station._draft_file())
        st = Station()
        self.assertEqual((st.cfg_path, st.cfg_dirty), (missing, True))
        self.assertEqual([b.name for b in st.cfg.boards], ["vx2730", "vx2740a", "vx2740b"])
        st.save_config(None, "admin1")
        cfg, _ = C.load_config(missing)
        self.assertEqual(cfg.boards[0].n_channels, 16)

    async def test_choosers(self):
        await self.login("oper1")
        r = await self.client.get("/api/browse", params={"dir": self.root})
        data = await r.json()
        self.assertIn("test.json", [e["name"] for e in data["entries"]])
        self.assertIn("computer", [p["label"] for p in data["places"]])
        await self.login("view1")
        self.assertEqual((await self.client.get("/api/browse", params={"dir": "/"})).status, 403)
        r = await self.client.get("/api/files/list", params={"dir": os.path.join(self.root, "data")})
        self.assertEqual(r.status, 200)
        self.assertEqual((await self.client.get("/api/files/list", params={"dir": "/"})).status, 403)


class CommandLineTests(unittest.TestCase):
    def test_user_commands(self):
        state = os.path.abspath(os.path.join(TMP, "web", "cli_state"))
        shutil.rmtree(state, ignore_errors=True)
        env = dict(os.environ, XDG_STATE_HOME=state, PYTHONPATH=str(PROJECT / "src"))
        p = subprocess.run([sys.executable, "-m", "vx27webdaq.web", "user", "add", "carol", "--role", "operator",
                            "--password-stdin"], input="a long password\n", capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        p = subprocess.run([sys.executable, "-m", "vx27webdaq.web", "user", "list"], capture_output=True, text=True, env=env)
        self.assertIn("carol", p.stdout)
        p = subprocess.run([sys.executable, "-m", "vx27webdaq.web", "--version"], capture_output=True, text=True, env=env)
        self.assertIn("Vx27webDAQ web v", p.stdout)


class PageTests(WebTestCase):
    async def test_page_files(self):
        r = await self.client.get("/")
        html = await r.text()
        self.assertEqual(r.status, 200)
        self.assertIn("Vx27webDAQ", html)
        self.assertNotIn("{{version}}", html)
        self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])
        for src in re.findall(r'(?:src|href)="(/static/[^"?]+)', html):
            self.assertEqual((await self.client.get(src)).status, 200, src)
        js = glob.glob(str(STATIC / "js" / "**" / "*.js"), recursive=True)
        imports = set()
        for path in js:
            for m in re.findall(r'from "(\.{1,2}/[^"]+)"', open(path, encoding="utf-8").read()):
                imports.add(os.path.normpath(os.path.join(os.path.dirname(path), m)))
        self.assertEqual(sorted(p for p in imports if not os.path.isfile(p)), [])      # every module exists

    def test_translated_texts(self):
        """Every text of the page that goes through t() or is marked T() has a Chinese and a Japanese translation
        with the same {values}, and so has
        every word the server sends for the page to show (states, statuses, roles, the parameters' reasons)."""
        js = "".join(p.read_text(encoding="utf-8") for p in (STATIC / "js").rglob("*.js"))
        langs = {}
        for name in ("zh", "ja"):                                       # Chinese and Japanese
            with open(STATIC / "i18n" / f"{name}.json", encoding="utf-8") as f:
                langs[name] = json.load(f)
        used = {text.replace("\\'", "'").replace('\\"', '"')
                for _, text in re.findall(r"""\b[tT]\(\s*(["'])((?:\\.|(?!\1).)*)\1""", js)}
        from vx27webdaq.web.accounts import ROLES
        used |= set(ROLES) | {"data", "runs", "home", "configuration", "CAEN libraries", "computer"}     # chooser places
        used |= {"ok", "failed", "mismatch", "cancelled", "exists", "skipped"}                          # conversions
        server = "".join(p.read_text(encoding="utf-8") for p in STATIC.parent.glob("*.py"))
        actions = set(re.findall(r"""\.activity\(\s*[^,()]+,\s*"([^"]*)\"""", server))                # the activity log
        self.assertGreater(len(actions), 30)
        used |= actions | {f"run ended: {phase}" for phase in ("finished", "failed")}
        used |= {"stop record", "time-out", "error"}                                                    # how a board ended
        used |= {"not read out", "no event", "not in this event", "no such board"}                       # combined view
        from vx27webdaq.core.models import MODELS
        used |= {m.text for m in MODELS.values()}                                                        # the models
        used |= {"one board", "each board triggers by itself", "independent boards: no common clock"}     # sync check
        cfg = C.default_config()
        for setup in C.SETUPS:                                          # the reasons in "What this board gets"
            for target in C.SOFTWARE_TARGETS:
                for source in C.PERIODIC_SOURCES:
                    for logic in C.LOGICS:
                        cfg.trigger.setup, cfg.trigger.software_target, cfg.trigger.periodic_source = setup, target, source
                        cfg.trigger.logic, cfg.trigger.busy_veto = logic, True
                        for sync in C.SYNC_MODES:
                            cfg.run.sync = sync
                            for k in range(len(cfg.boards)):
                                used |= {s.why for s in C.plan(cfg, k) if s.why}
        for combine in C.COMBINES:                                      # the two channel logics
            for setup in ("master", "self", "logic_or"):
                for out in C.MASTER_OUTS:
                    lab = C.lab_setup()
                    lab.trigger.setup, lab.trigger.combine, lab.trigger.master_out, lab.trigger.logic_b = setup, combine, out, "Majority"
                    lab.boards[0].channels[3].itl = "B"
                    used |= {s.why for k in range(3) for s in C.plan(lab, k) if s.why}
        io = C.lab_setup()                                              # the front panel
        io.boards[0].io_start, io.boards[0].io_veto, io.boards[0].io_veto_width_ns, io.boards[0].io_veto_polarity = "SINedge", "SIN", 100, "ActiveLow"
        io.boards[2].io_trg_out, io.boards[2].io_gpio_out, io.boards[2].io_tstamp_reset = "TestPulse", "Run", "GPIO"
        for dac in ("Static", "ChInput"):
            io.boards[1].io_dac_out = dac
            used |= {s.why for k in range(3) for s in C.plan(io, k) if s.why}
        three = C.default_config()
        three.boards.append(C.Board("b2", "dig2://x", "V2740", channels=C.channels_for("V2740")))
        used |= {s.why for s in C.plan(three, 1) if s.why}
        holes = re.compile(r"\{(\w+)\}")
        for name, texts in langs.items():
            missing = sorted(text for text in used if text not in texts)
            self.assertEqual(missing, [], name)
            unused = sorted(k for k in texts if k not in used)
            self.assertLess(len(unused), 40, (name, unused))             # old texts do not pile up
            wrong = [k for k, v in texts.items() if sorted(holes.findall(k)) != sorted(holes.findall(v))]
            self.assertEqual(wrong, [], name)                            # every {value} in its place


if __name__ == "__main__":
    unittest.main()
