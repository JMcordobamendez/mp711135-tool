import asyncio
import contextlib
import os
import select
import socket
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend import config as cfg
from backend import main
from backend.plug import Plug, PlugError
from tests.fake_device import FakeMP711135, FakePlug


def wait_until(pred, timeout=5.0, interval=0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(interval)
    return False


@pytest.fixture
def port(tmp_path, monkeypatch):
    path = str(tmp_path / "mp711135")
    monkeypatch.setattr(cfg, "PORT", path)
    monkeypatch.setattr(cfg, "TIMEOUT", 0.3)
    monkeypatch.setattr(cfg, "POLL_HZ", 20)
    monkeypatch.setattr(main, "SETPOINT_SYNC_S", 0.2)
    return path


@pytest.fixture
def fake(port):
    dev = FakeMP711135(port).start()
    yield dev
    dev.stop()


@pytest.fixture
def client(fake):
    with TestClient(main.app) as c:
        yield c


def test_idn_and_state(client):
    assert "MP711135" in client.get("/idn").json()["raw"]
    s = client.get("/state").json()
    assert s["output"] is False
    assert s["voltage_limit"] == 62.0
    assert s["measurement"]["mode"] == "STANDBY"


class TcpBridge:
    """Shares a serial port over TCP, as ser2net does."""

    def __init__(self, path):
        self.path = path
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        self.conn = None
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                self.conn, _ = self.server.accept()
            except OSError:
                return
            tty = os.open(self.path, os.O_RDWR | os.O_NOCTTY)
            try:
                while True:
                    for fd in select.select([self.conn, tty], [], [])[0]:
                        if fd is self.conn:
                            data = self.conn.recv(1024)
                            if not data:
                                raise ConnectionError
                            os.write(tty, data)
                        else:
                            self.conn.sendall(os.read(tty, 1024))
            except (OSError, ValueError):
                pass
            finally:
                os.close(tty)
                self.conn.close()

    def stop(self):
        self.server.close()
        if self.conn:
            with contextlib.suppress(OSError):
                self.conn.shutdown(socket.SHUT_RDWR)


def test_supply_on_another_machine(fake, monkeypatch):
    bridge = TcpBridge(cfg.PORT)
    monkeypatch.setattr(cfg, "PORT", f"socket://127.0.0.1:{bridge.port}")
    with TestClient(main.app) as c:
        assert c.put("/voltage", json={"value": 3.3}).json() == {"voltage_setpoint": 3.3}
        assert c.put("/output", json={"on": True}).json() == {"output": True}
        assert c.post("/stop").json() == {"output": False}

        # The network goes down: reported as such, and back on its own.
        bridge.conn.shutdown(socket.SHUT_RDWR)
        assert wait_until(lambda: c.get("/state").status_code == 200)
        bridge.stop()
        assert wait_until(lambda: not main.app.state.device_connected)
        assert c.post("/stop").status_code == 503


def test_set_values_round_trip(client, fake):
    assert client.put("/voltage", json={"value": 12.5}).json() == {"voltage_setpoint": 12.5}
    assert client.put("/current", json={"value": 0.5}).json() == {"current_setpoint": 0.5}
    assert client.put("/voltage-limit", json={"value": 30}).json() == {"voltage_limit": 30.0}
    assert client.put("/current-limit", json={"value": 2}).json() == {"current_limit": 2.0}
    assert client.put("/output", json={"on": True}).json() == {"output": True}
    # 12.5 V into 10 ohm wants 1.25 A > 0.5 A limit -> constant current.
    m = client.get("/measurements").json()
    assert m["mode"] == "CC"
    assert m["current"] == pytest.approx(0.5)


@pytest.mark.parametrize(
    "path,value", [("/voltage", 61), ("/voltage", -1), ("/current", 10.5), ("/voltage-limit", 63)]
)
def test_out_of_range_rejected(client, path, value):
    assert client.put(path, json={"value": value}).status_code == 422


def test_fault_reset(client, fake):
    client.put("/voltage", json={"value": 20})
    client.put("/voltage-limit", json={"value": 10})
    client.put("/output", json={"on": True})
    assert client.get("/measurements").json()["ovp_fault"] is True
    m = client.post("/faults/reset").json()
    assert m["ovp_fault"] is False and m["mode"] == "STANDBY"


def test_stale_reply_does_not_desync(client, fake):
    fake.inject("99.99\n")  # e.g. a reply that arrived after its query timed out
    time.sleep(0.05)
    assert client.put("/voltage", json={"value": 3.3}).json() == {"voltage_setpoint": 3.3}


def test_starts_without_device_and_recovers(port):
    with TestClient(main.app) as client:
        assert client.get("/idn").status_code == 503
        dev = FakeMP711135(port).start()
        try:
            assert wait_until(lambda: client.get("/idn").status_code == 200)
        finally:
            dev.stop()


def test_recovers_after_unplug(port, fake):
    with TestClient(main.app) as client:
        assert client.get("/idn").status_code == 200
        fake.stop()
        assert wait_until(lambda: client.get("/idn").status_code == 503)
        fake.start()
        assert wait_until(lambda: client.get("/idn").status_code == 200)


def test_websocket_streams_measurements_and_panel_changes(client, fake):
    with client.websocket_connect("/ws/measurements") as ws:
        msg = ws.receive_json()
        assert msg["device_connected"] is True
        assert "voltage" in msg and "sequence" in msg
        # Someone turns the knob on the front panel.
        with fake._lock:
            fake.voltage = 7.77
        for _ in range(60):
            msg = ws.receive_json()
            if msg.get("setpoints", {}).get("voltage_setpoint") == 7.77:
                break
        else:
            pytest.fail("front-panel change never reached the WebSocket")


def test_sequence_ramp(client, fake):
    client.put("/voltage", json={"value": 0})
    r = client.post(
        "/sequence",
        json={
            "steps": [
                {"voltage": 0, "output": True, "current": 1},
                {"voltage": 5, "ramp_s": 0.5},
                {"voltage": 2, "hold_s": 0.1},
            ],
            "repeat": 2,
        },
    )
    assert r.status_code == 200 and r.json()["running"] is True
    assert wait_until(lambda: client.get("/sequence").json()["running"] is False)
    status = client.get("/sequence").json()
    assert status["error"] is None
    volts = [float(c.split()[1]) for c in fake.commands if c.startswith("VOLTage ")]
    # A ramp is many small steps, not a jump straight to 5 V.
    assert len([v for v in volts if 0 < v < 5]) >= 4
    assert volts[-1] == 2.0
    assert fake.output is True


def test_sequence_stop(client, fake):
    client.post("/sequence", json={"steps": [{"voltage": 1, "hold_s": 30}]})
    assert client.get("/sequence").json()["running"] is True
    assert client.delete("/sequence").json()["running"] is False


def test_sequence_aborts_on_protection_trip(client, fake):
    client.put("/voltage-limit", json={"value": 5})
    r = client.post(
        "/sequence", json={"steps": [{"voltage": 0, "output": True}, {"voltage": 10, "hold_s": 5}]}
    )
    assert r.status_code == 200
    assert wait_until(lambda: client.get("/sequence").json()["running"] is False)
    assert "OVP" in client.get("/sequence").json()["error"]


def test_sequence_validation(client):
    assert client.post("/sequence", json={"steps": []}).status_code == 422
    assert client.post("/sequence", json={"steps": [{"voltage": 70}]}).status_code == 422


def test_ramp_duration_is_wall_clock(client, fake):
    # Serial round-trips must not stretch the ramp beyond ramp_s.
    t0 = time.monotonic()
    client.post("/sequence", json={"steps": [{"voltage": 10, "ramp_s": 2.0}]})
    assert wait_until(lambda: client.get("/sequence").json()["running"] is False)
    assert time.monotonic() - t0 < 2.4


def test_stop_cancels_sequence_and_turns_output_off(client, fake):
    steps = [{"voltage": 5, "output": True, "hold_s": 0.05}, {"voltage": 3, "output": True}]
    client.post("/sequence", json={"steps": steps, "repeat": 1000})
    assert wait_until(lambda: fake.output)
    assert client.post("/stop").json() == {"output": False}
    assert client.get("/sequence").json()["running"] is False
    time.sleep(0.4)  # nothing left behind may switch it back on
    assert fake.output is False
    assert [c for c in fake.commands if c.startswith("OUTPut O")][-1] == "OUTPut OFF"


def test_stop_reports_failure_without_device(port):
    with TestClient(main.app) as client:
        assert client.post("/stop").status_code == 503


def test_cancelled_call_keeps_the_lock_until_its_command_is_sent():
    sent = []

    def slow_on():
        time.sleep(0.2)
        sent.append("ON")

    async def scenario():
        app = SimpleNamespace(state=SimpleNamespace(device_lock=asyncio.Lock()))
        on = asyncio.create_task(main.call(app, slow_on))
        await asyncio.sleep(0.05)
        on.cancel()
        await main.call(app, sent.append, "OFF")
        with pytest.raises(asyncio.CancelledError):
            await on
        await asyncio.sleep(0.3)

    asyncio.run(scenario())
    assert sent == ["ON", "OFF"]


# ---- bench plug ----
@pytest.fixture
def plug(monkeypatch):
    fake_plug = FakePlug()
    monkeypatch.setattr(main, "Plug", lambda *_: fake_plug)
    return fake_plug


def test_plug_not_configured(client):
    assert client.get("/plug").json() == {"configured": False, "on": None}
    assert client.put("/plug", json={"on": True}).status_code == 503


def test_plug_on_and_not_answering(plug, client, fake):
    assert client.put("/plug", json={"on": True}).json() == {"configured": True, "on": True}
    assert "OUTPut ON" not in fake.commands
    plug.fails = True
    assert client.get("/plug").json() == {"configured": True, "on": None}
    assert client.put("/plug", json={"on": False}).status_code == 503


def test_plug_off_turns_the_output_off_first(plug, client, fake):
    plug.on = True
    client.put("/output", json={"on": True})
    client.post("/sequence", json={"steps": [{"voltage": 5, "output": True, "hold_s": 60}]})
    seen = []
    plug.on_set = lambda on: seen.append((on, fake.output, main.app.state.sequence.status.running))
    assert client.put("/plug", json={"on": False}).json()["on"] is False
    assert seen == [(False, False, False)]


def test_plug_off_works_without_the_supply(plug, port):
    plug.on = True
    with TestClient(main.app) as c:
        assert c.put("/plug", json={"on": False}).json()["on"] is False


class KasaDevice:
    def __init__(self, mac="AA:BB:CC:DD:EE:FF"):
        self.mac, self.is_on, self.log, self.errors = mac, False, [], 0

    async def update(self):
        if self.errors:
            self.errors -= 1
            raise ConnectionError("403")
        self.log.append("update")

    async def turn_on(self):
        self.log.append("on")
        self.is_on = True

    async def turn_off(self):
        self.log.append("off")
        self.is_on = False

    async def disconnect(self):
        self.log.append("disconnect")


@pytest.fixture
def kasa(monkeypatch):
    device = KasaDevice()

    async def discover_single(host, credentials):
        return device

    module = SimpleNamespace(
        Credentials=lambda *a: a, Discover=SimpleNamespace(discover_single=discover_single)
    )
    monkeypatch.setitem(sys.modules, "kasa", module)
    return device


def run_plug(coro):
    async def go():
        return await coro(Plug("192.0.2.1", "aa-bb-cc-dd-ee-ff", "user", "secret"))

    return asyncio.run(go())


def test_real_plug_switches_and_reads_back(kasa):
    async def go(p):
        return [await p.set(True), await p.is_on(), await p.set(False)]

    assert run_plug(go) == [True, True, False]


def test_real_plug_retries_once_on_an_expired_session(kasa):
    async def go(p):
        await p.is_on()
        kasa.errors = 1
        return await p.set(True)

    # The failed read-back leaves the plug on; the retry reconnects and confirms.
    assert run_plug(go) is True
    assert "disconnect" in kasa.log


def test_real_plug_gives_up(kasa):
    kasa.errors = 9
    with pytest.raises(PlugError):
        run_plug(lambda p: p.is_on())
    assert kasa.errors == 7


def test_real_plug_never_switches_another_one(kasa):
    kasa.mac = "11:22:33:44:55:66"
    kasa.is_on = True
    with pytest.raises(PlugError):
        run_plug(lambda p: p.set(False))
    assert kasa.is_on and "off" not in kasa.log
