# MP711135 Tool

<p>
  <img src="docs/images/ui-screenshot.png" alt="MP711135 Tool, desktop" width="74%">
  <img src="docs/images/ui-mobile.png" alt="MP711135 Tool, phone" width="22%">
</p>

Web interface to remotely control and monitor the **MP711135** (Multicomp Pro) DC power supply from the browser, instead of operating it from its physical controls. The backend talks to the device over **USB using SCPI commands** through a serial port (**pyserial**), and exposes that functionality to a frontend via a **FastAPI**-built API.

## What the application does

- **Real-time monitoring** of the output: measured voltage, current and power, with a graph of their evolution over time.
- **Output control**: set voltage and current limit (−/+ buttons, slider, or type the value and press Enter), and turn the output on/off.
- **Presets**: one-click voltage/current combinations (3.3 V, 5 V, 12 V… or your own with **+ SAVE**), stored in the browser.
- **Front-panel sync**: setpoints and limits changed with the supply's own knobs show up in the web UI within about a second.
- **Data logger**: record V/I/P while the page is open, with energy (Wh) and charge (Ah) counters, and export it as CSV.
- **Sequences and ramps**: a list of steps (voltage, optional current limit, output on/off, ramp time, hold time) with repeats, run by the backend so it keeps going if the browser is closed, and aborted if a protection trips. **SOFT START** fills in a 0 V → setpoint ramp.
- **Works on a phone**: the layout stacks into one column on narrow screens.
- **Protection configuration**: adjust OVP (overvoltage) and OCP (overcurrent) thresholds.
- **Fault detection and warning**: overvoltage, overcurrent or overtemperature, with clear visual indication and a reset option.
- **Regulation mode indication**: shows the active mode (CV - constant voltage / CC - constant current).

In short: the app replaces the MP711135's physical panel with a web panel, designed to adjust and monitor the power supply from the PC while working at the bench.

### Using sequences and ramps

The **SEQUENCE · RAMPS** panel (below the graph) runs a list of steps, top to bottom. Each step:

1. switches the output if **OUTPUT** is `ON`/`OFF` (`—` leaves it as it is; click to cycle),
2. sets the current limit if **CURR A** has a value (empty = keep),
3. goes to **VOLT V** — jumping if **RAMP s** is 0, or rising/falling linearly over **RAMP s** seconds from the previous step's voltage,
4. stays there for **HOLD s** seconds, then moves on.

**REPEAT** runs the whole list several times; after the last step the supply stays at the last values. **▶ START** / **■ STOP** start and stop it, and it also stops by itself if OVP, OCP or OTP trips. Example — ramp from 0 to 12 V in 10 s:

| # | VOLT V | CURR A | OUTPUT | RAMP s | HOLD s |
|---|---|---|---|---|---|
| 1 | 0 | 1.5 | ON | 0 | 0 |
| 2 | 12 | | — | 10 | 0 |

**SOFT START** fills this in for you (0 V → current setpoint in 5 s). The sequence runs on the backend, so it keeps going if you close the page; the step list itself is remembered in your browser.

## The device

The MP711135 is a single-channel bench DC power supply with a built-in multimeter (DMM).

- **Output:** 0-60V / 0-10A, 300W
- **Resolution:** 10mV / 1mA (setting and reading)
- **Protections:** OVP 0-61V, OCP 0-10.1A, OTP 85°C
- **Communication:** USB, SCPI-compatible
- **Display:** 2.8" color LCD (240×320)
- **Built-in DMM:** AC/DC voltage and current, resistance, capacitance, continuity and diode test

> ⚠️ The available SCPI programming manual only documents **power supply** commands, not the DMM's. The interface's multimeter mode depends on obtaining that additional documentation; until then it remains out of the actual scope of control.
>
> **Tested against real hardware:** assuming the DMM would respond to generic 34401A-style SCPI commands (`MEASure:VOLTage:DC?`, `MEASure:CURRent:DC?`, `MEASure:ALL?`, `FUNCtion?`, `CONFigure?`, plus AC/resistance/capacitance/continuity/diode), they were tested over the same serial port with the supply powered on at a known voltage (3.3V, no load). The DC commands returned no error, but their readings **exactly matched the power supply's own measurement** (not the DMM's physical probes), and the rest (AC, resistance, capacitance, continuity, diode) returned `ERR`. Conclusion: the firmware does not expose the built-in DMM over SCPI with this command set — it only redirects to the power supply's measurement channel. Without DMM-specific SCPI documentation, the multimeter mode is not remotely controllable; it likely only works from the physical panel.

### Available SCPI commands (power supply)

**Measurement**
- `MEASure:VOLTage?` / `MEASure:CURRent?` / `MEASure:POWer?`
- `MEASure:ALL?` — voltage, current and power in a single query
- `MEASure:ALL:INFO?` — also includes fault status (OVP/OCP/OTP) and operating mode (standby/CV/CC/fault)

**Output configuration**
- `OUTPut {ON|OFF}` / `OUTPut?`
- `CURRent <value>` / `CURRent?`
- `CURRent:LIMit <value>` / `CURRent:LIMit?` (OCP)
- `VOLTage <value>` / `VOLTage?`
- `VOLTage:LIMit <value>` / `VOLTage:LIMit?` (OVP)

**System**
- `SYSTem:LOCal` / `SYSTem:REMote`
- `*IDN?` / `*RST`

## Architecture

```mermaid
flowchart LR
    subgraph Cliente["Browser"]
        UI["HTML/JS Frontend\n(measurements + controls)"]
    end

    subgraph Servidor["Python Backend"]
        API["FastAPI\nREST endpoints"]
        WS["WebSocket\n/ws/measurements"]
        DEV["device.py module\n(pyserial wrapper)"]
    end

    HW["MP711135\n(SCPI over USB)"]

    UI -- "GET/POST\n/voltage /current /output ..." --> API
    UI <-- "real-time measurements" --> WS
    API --> DEV
    WS --> DEV
    DEV -- "SCPI commands\n(pyserial)" --> HW
    HW -- "SCPI responses" --> DEV
```

**Flow:**
1. The frontend makes REST requests to FastAPI to adjust voltage, current, OVP/OCP limits and turn the output on/off.
2. A WebSocket (`/ws/measurements`) pushes measurements (voltage/current/power/status) periodically to refresh the UI in real time without constant polling.
3. Both the REST endpoints and the WebSocket go through the `device.py` module, which centralizes the serial connection (pyserial) and translates Python calls into SCPI commands.
4. `device.py` is the only point that talks to the hardware over USB, avoiding conflicting concurrent access to the serial port.

## How to run the application

Designed to run on the Raspberry Pi (or another host) where the MP711135 is connected via USB; the browser controlling the power supply can be on any other machine on the same local network.

### Automatic installation (recommended): `install.sh`

With the MP711135 connected via USB:

```bash
./install.sh
```

Don't run it with `sudo`: it will only ask for a password for the specific steps that need it. The script:

1. Creates the venv and installs the backend dependencies.
2. Detects the connected USB-serial adapter (`idVendor`/`idProduct`) and installs a udev rule that gives it a stable path, `/dev/mp711135`, so it survives the device switching `/dev/ttyUSBx` on reconnection. If no adapter is connected when the script runs, it defaults to the CH340 chip ID (the one shipped with the MP711135) — connect it and re-run `install.sh`, or edit the rule by hand if your adapter is different.
3. Adds your user to the `dialout` group if needed.
4. Installs and starts two systemd services, `mp711135-backend` and `mp711135-frontend`, enabled to start automatically on every reboot.

It can be safely re-run (e.g. after a `git pull`): it reinstalls dependencies and restarts the services with the updated code.

Useful commands after installing:

```bash
systemctl status mp711135-backend mp711135-frontend   # status
journalctl -u mp711135-backend -f                      # live backend logs
sudo systemctl restart mp711135-backend                # restart after a manual change
```

### Manual installation (alternative, step by step)

#### 1. udev rule (once per host)

The USB-serial adapter (CH340) has no serial number, so Linux doesn't guarantee the same `/dev/ttyUSBx` after each reconnection (e.g. it may switch from `ttyUSB0` to `ttyUSB1`). For the backend to always find the device at the same path, you need to create a udev rule that generates a fixed `/dev/mp711135` symlink:

```bash
sudo tee /etc/udev/rules.d/99-mp711135.rules <<'EOF'
SUBSYSTEM=="tty", ATTRS{idVendor}=="1a86", ATTRS{idProduct}=="7523", SYMLINK+="mp711135"
EOF
sudo udevadm control --reload-rules
sudo udevadm trigger
```

Verify the symlink appears with the MP711135 connected: `ls -l /dev/mp711135` (it should point to a `ttyUSBx`). If the USB-serial adapter is different (not CH340), find its `idVendor`/`idProduct` with `lsusb` and adjust the rule.

#### 2. Backend (FastAPI + pyserial)

```bash
cd mp711135-tool
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
.venv/bin/uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

- The default serial port is `/dev/mp711135` (the stable symlink created above). The user running the command must belong to the `dialout` group to access it without `sudo`.
- It can be overridden with environment variables if needed: `MP711135_PORT`, `MP711135_BAUD`, `MP711135_TIMEOUT`, `MP711135_POLL_HZ` (see `backend/config.py`).
- If the supply is plugged into another machine, share its port there over raw TCP (e.g. with [ser2net](https://github.com/cminyard/ser2net), `connector: serialdev,/dev/mp711135,115200n81,local` and `kickolduser: true`) and set `MP711135_PORT=socket://<host>:<port>`. That port has no password: let only the backend's host reach it.
- If the USB gets disconnected, the interface's **USB · SCPI** indicator turns red (the backend detects the failure when reading/writing over the serial port and notifies it via WebSocket). The backend retries reopening `/dev/mp711135` on every polling cycle; when the cable is reconnected, it recovers on its own without restarting anything.
- `--host 0.0.0.0` is necessary so other machines on the LAN can reach the API; with `127.0.0.1` (uvicorn's default) it would only be accessible from the host itself.
- If the MP711135 is connected it switches it to remote mode on startup; you can verify with `curl http://localhost:8000/idn`. If it isn't connected (or is powered off) the backend still starts, shows **USB · SCPI** as disconnected, and keeps retrying until it appears.

#### 3. Frontend

`frontend/MP711135.dc.html` is a static file that must be served over HTTP (not opened with `file://`, because the runtime does `fetch()` against its own URL). From the same host as the backend:

```bash
cd frontend
python3 -m http.server 8080 --bind 0.0.0.0
```

And from the browser (on the Pi itself or another machine on the LAN): `http://<Pi-IP>:8080/MP711135.dc.html`.

The component has a `backendUrl` prop which is the API URL the frontend uses. By default it is empty, which means "the same host that served the page, port 8000" — so if the backend and frontend run on the same Pi, it just works whatever its IP is. Over HTTPS it means `/api` on that same host, since the page is then behind a proxy (see [Lab page](#lab-page)). Set it in the `data-props` of the `<script data-dc-script>` in `MP711135.dc.html` only if the backend runs on a different host or port.

React, Babel and the IBM Plex fonts are vendored in `frontend/vendor/`, so the interface loads on a LAN without internet access.

> **Tip:** the link you use from the browser (`http://<Pi-IP>:8080/...`) still depends on the Pi's IP. Since the Pi gets its IP via DHCP, reserve it in the router (fixed assignment by MAC) so a saved bookmark keeps working.

### REST API

| Method | Path | What it does |
|---|---|---|
| GET | `/idn` | Device identification |
| GET | `/state` | Output, setpoints, limits and a measurement |
| GET | `/measurements` | Voltage, current, power, faults, mode |
| PUT | `/output` `/voltage` `/current` `/voltage-limit` `/current-limit` | Set a value (`{"on": true}` / `{"value": 12.5}`) |
| POST | `/faults/reset` | Clear a latched OVP/OCP (turns the output off) |
| POST | `/stop` | Stop button: cancel any sequence, turn the output off and confirm it by reading it back |
| GET / POST / DELETE | `/sequence` | Status / start (`{"steps": [...], "repeat": 1}`) / stop a sequence |
| WS | `/ws/measurements` | Measurements at `MP711135_POLL_HZ`, plus setpoints about once a second and sequence status |

Interactive docs are at `http://<Pi-IP>:8000/docs`.

## Lab page

`frontend/lab.html` is the main menu of the remote lab (in Spanish): the bench camera, the supply's live state, a stop button and links to each instrument. `frontend/osciloscopio.html` shows [WaveForms](#waveforms-in-the-browser) with the same stop button.

It expects everything on its own origin: the backend under `/api` and [go2rtc](https://github.com/AlexxIT/go2rtc) (stream `tapo_c210`) under `/camara`, and WaveForms under `/osciloscopio`. With Caddy, where `solo_lan` is a snippet that rejects clients from outside the LAN:

```caddyfile
http://lab.lan {
	# route: handle would otherwise run before solo_lan's abort.
	route {
		import solo_lan
		redir / /lab.html 302
		handle_path /api/* {
			reverse_proxy localhost:8000
		}
		# Only the player and this one stream: go2rtc's own API stays private.
		handle /camara/video-rtc.js {
			rewrite * /video-rtc.js
			reverse_proxy localhost:1984
		}
		handle /camara/api/ws {
			rewrite * /api/ws?src=tapo_c210
			reverse_proxy localhost:1984
		}
		# WaveForms has no password: only this page may open it, not any other
		# site that happens to be open in the same browser.
		@waveforms {
			path /osciloscopio/ws
			header Origin http://lab.lan
		}
		handle @waveforms {
			rewrite * /
			reverse_proxy localhost:6080
		}
		handle /osciloscopio/ws {
			respond 403
		}
		handle_path /osciloscopio/novnc/* {
			root * /usr/share/novnc
			file_server
		}
		handle {
			reverse_proxy localhost:8080
		}
	}
}
```

To reach it from the internet, serve the same routes over HTTPS on a name of its own, with a sign-in in front of every one of them (e.g. `forward_auth` to [oauth2-proxy](https://github.com/oauth2-proxy/oauth2-proxy), limited to your own address) instead of `solo_lan`. None of this has a password, and WaveForms can run programs on the Pi. Inside `route`, after the sign-in, also drop the `Cookie` header and refuse anything but GET and HEAD, and every WebSocket, whose `Origin` isn't the page's own.

To try it without hardware, with a simulated supply (Linux or WSL):

```bash
LAB_CAMERA=http://camara3d.lan .venv/bin/python -m tests.lab_dev   # http://localhost:8080/lab.html
```

### Bench power

Optional: a TP-Link Tapo smart plug feeding the supply and the scope gets a card on the lab page, which stays hidden until the plug is configured. Switching it off first stops any sequence and turns the supply's output off. Whatever must keep working (the Pi, the router, the camera) goes on another socket.

The backend needs Python 3.11 or later and these variables, e.g. from a systemd drop-in with `EnvironmentFile=` for the account:

| Variable | Value |
|---|---|
| `MP711135_PLUG_HOST` | The plug's IP (reserve it in the router) |
| `MP711135_PLUG_MAC` | Its MAC: a plug with any other is never switched |
| `TAPO_EMAIL`, `TAPO_PASSWORD` | The Tapo account it is paired with |

Like the rest of the API, it has no password: anyone on the LAN can switch the bench. It is not an emergency stop; keep a physical switch within reach.

### WaveForms in the browser

`deploy/waveforms/` runs Digilent's WaveForms on the Raspberry Pi, on a virtual screen (TigerVNC) shown by [noVNC](https://novnc.com), connected to an Analog Discovery Pro ADP3450 over Ethernet. The first visit starts it; it stops 30 minutes after the last one leaves, which also stops the instruments ("On Close: Stop") and frees the scope for other computers. **That includes unattended recordings**: keep the page open while they run.

It needs WaveForms and the Adept runtime from Digilent, plus `apt install tigervnc-standalone-server novnc websockify openbox`. The scope's address is in `lab-waveforms.service` (`IPAddressAllow=`) and `home/.digilent_dvctbl.txt`. From `deploy/waveforms/`:

```bash
sudo install -m644 sysusers.conf /etc/sysusers.d/lab-waveforms.conf && sudo systemd-sysusers
sudo install -m755 lab-waveforms /usr/local/bin/
sudo install -m644 *.service *.socket /etc/systemd/system/
sudo mkdir -p /usr/local/share/lab-waveforms /usr/local/lib/lab-waveforms && sudo cp -r home lab-theme.qss /usr/local/share/lab-waveforms/
sudo gcc -shared -fPIC -O2 -Wall -o /usr/local/lib/lab-waveforms/lab-theme.so lab-theme.c
sudo systemctl daemon-reload && sudo systemctl enable --now lab-waveforms-proxy.socket
```

To get the lab page's colours, choose *Settings → Options → Color: Black*. WaveForms saves an edited style sheet but does not apply it on the next start, so `lab-theme.so`, preloaded into it, swaps that theme for `lab-theme.qss`; the other themes stay as they are. To undo it, delete `lab-theme.so` and restart `lab-waveforms`.

There is no password, and WaveForms can run programs from its Script tool, so anyone on the LAN can run code as `lab-waveforms`. That user has no home on the Pi beyond its own state, cannot reach the Pi's services or the rest of the LAN (it can reach the internet), and gets CPU last. To start over with the original settings, stop the service and empty `/var/lib/lab-waveforms`.

## Development and tests

`tests/fake_device.py` simulates the MP711135 on a pseudo-terminal (with a 10 Ω load, so CV/CC and OVP/OCP behave realistically). It lets you run the whole app without hardware:

```bash
.venv/bin/python -m tests.fake_device /tmp/mp711135 &
MP711135_PORT=/tmp/mp711135 .venv/bin/uvicorn backend.main:app --port 8000
```

Tests (also run by GitHub Actions on every push and PR):

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
node tests/check_frontend.js   # syntax check of the UI's component script
```

## Current status

- `frontend/MP711135.dc.html` — control interface connected to the real backend: `GET /state` on load, WebSocket `/ws/measurements` for live measurements, and `PUT`/`POST` to adjust setpoints, OVP/OCP limits and turn the output on/off. The simulated multimeter mode was removed (see the note about the DMM above).
- Backend (pyserial + FastAPI): implemented. Modules `device.py` (SCPI communication), `main.py` (REST endpoints + WebSocket) and `models.py` (Pydantic validation). Includes open CORS (`allow_origins=["*"]`) so the frontend, served from a different origin/port, can call the API.
- Real connection to the device over USB: **verified** against real hardware (`multicomp pro,MP711135,25281600,FV:V2.0.0` via `/dev/ttyUSB0`, CH340 adapter). Tested: `/idn`, `/state`, `/measurements`, `PUT /voltage` `/current` `/voltage-limit` `/current-limit` `/output`, `POST /faults/reset`, WebSocket `/ws/measurements` (5Hz stream) and range validation (422 for out-of-range values).
- Frontend integration with the real backend: **done and tested** on the LAN (backend on the Raspberry Pi, browser on another machine).
- Typed values, presets, front-panel sync, data logger, sequences/ramps, phone layout, offline assets and USB-reconnect handling: tested against the simulated device (`tests/fake_device.py`, pytest + GitHub Actions); **pending confirmation on the real hardware**.

## Stack

- **Backend:** Python, pyserial, FastAPI
- **Device communication:** SCPI over USB (serial port)
- **Frontend:** HTML/JS, connected to the backend via REST + WebSocket

## License

This project is licensed under the [MIT License](LICENSE) — free to use, copy, modify and distribute, including for commercial purposes.
