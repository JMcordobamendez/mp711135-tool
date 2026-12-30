"""Runs the lab page with a simulated supply and bench plug, for trying it without hardware.

    LAB_CAMERA=http://camara3d.lan python -m tests.lab_dev

Page at http://localhost:8080/lab.html. The backend talks to FakeMP711135,
never to a real supply. LAB_CAMERA (optional) is a go2rtc server to take the
picture from; without it the page shows the camera as unavailable.
"""

import asyncio
import os
import tempfile
from pathlib import Path

import httpx
import uvicorn
import websockets
from starlette.applications import Starlette
from starlette.responses import Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocketDisconnect

from backend import config as cfg
from backend import main
from tests.fake_device import FakeMP711135, FakePlug

CAMERA = os.environ.get("LAB_CAMERA", "").rstrip("/")
FRONTEND = Path(__file__).resolve().parent.parent / "frontend"


async def camera_script(request):
    if not CAMERA:
        return Response(status_code=503)
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.get(f"{CAMERA}/video-rtc.js")
    except httpx.HTTPError:
        return Response(status_code=502)
    return Response(r.content, r.status_code, media_type="text/javascript")


async def camera_ws(ws):
    await ws.accept()
    url = CAMERA.replace("http", "ws", 1) + "/api/ws?src=tapo_c210"
    try:
        async with websockets.connect(url, max_size=None) as cam:

            async def to_camera():
                while True:
                    await cam.send(await ws.receive_text())

            async def to_browser():
                async for msg in cam:
                    await (ws.send_bytes(msg) if isinstance(msg, bytes) else ws.send_text(msg))

            tasks = [asyncio.create_task(to_camera()), asyncio.create_task(to_browser())]
            _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        await ws.close()
    except (OSError, RuntimeError, WebSocketDisconnect, websockets.WebSocketException):
        pass


page = Starlette(
    routes=[
        Mount("/api", main.app),
        Route("/camara/video-rtc.js", camera_script),
        WebSocketRoute("/camara/api/ws", camera_ws),
        Mount("/", StaticFiles(directory=FRONTEND)),
    ]
)


async def run():
    # Port 8000 is where MP711135.dc.html looks for its backend.
    servers = [
        uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        for app, port in ((main.app, 8000), (page, 8080))
    ]
    print("Simulated lab at http://localhost:8080/lab.html", flush=True)
    await asyncio.gather(*(s.serve() for s in servers))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        cfg.PORT = os.path.join(tmp, "mp711135")
        fake = FakeMP711135(cfg.PORT).start()
        fake.voltage = 12.0
        main.Plug = lambda *_: FakePlug(on=True)
        try:
            asyncio.run(run())
        finally:
            fake.stop()
