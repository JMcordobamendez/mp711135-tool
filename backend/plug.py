from __future__ import annotations

import asyncio
import contextlib
import time


class PlugError(Exception):
    pass


class Plug:
    """The TP-Link Tapo smart plug that powers the bench, over the LAN.

    `mac` guards against a changed IP: another plug on the same account (the
    3D printer's, say) would obey just the same.
    """

    TIMEOUT_S = 8.0
    CACHE_S = 2.0  # several open pages share one read

    def __init__(self, host: str, mac: str, email: str, password: str):
        self.configured = bool(host and mac)
        self._host = host
        self._mac = _normalize(mac)
        self._email = email
        self._password = password
        self._device = None
        self._lock = asyncio.Lock()
        self._read_at = float("-inf")

    async def _connect(self):
        try:
            from kasa import Credentials, Discover
        except ImportError as exc:
            raise PlugError("python-kasa is not installed (it needs Python 3.11)") from exc
        device = await Discover.discover_single(
            self._host, credentials=Credentials(self._email, self._password)
        )
        if device is None:
            raise PlugError(f"no plug at {self._host}")
        try:
            await device.update()
            if _normalize(device.mac) != self._mac:
                raise PlugError(f"the plug at {self._host} is not the bench's")
        except BaseException:
            with contextlib.suppress(Exception):
                await device.disconnect()
            raise
        self._device = device  # only once checked

    async def _run(self, on: bool | None) -> bool:
        if self._device is None:
            await self._connect()
        elif on is None:
            await self._device.update()
        if on is not None:
            await (self._device.turn_on() if on else self._device.turn_off())
            await self._device.update()
        return self._device.is_on

    async def _access(self, on: bool | None) -> bool:
        if not self.configured:
            raise PlugError("no bench plug configured")
        async with self._lock:
            if on is None and self._device and time.monotonic() - self._read_at < self.CACHE_S:
                return self._device.is_on
            # The session may have expired since the last use: retry once on a new one.
            for last_try in (False, True):
                try:
                    value = await asyncio.wait_for(self._run(on), self.TIMEOUT_S)
                except PlugError:
                    await self._drop()
                    raise
                except Exception as exc:
                    await self._drop()
                    if last_try:
                        raise PlugError(f"the plug does not answer: {type(exc).__name__}") from exc
                else:
                    self._read_at = time.monotonic()
                    return value

    async def is_on(self) -> bool:
        return await self._access(None)

    async def set(self, on: bool) -> bool:
        """Switches the plug and returns the state it reports afterwards."""
        return await self._access(on)

    async def _drop(self) -> None:
        device, self._device = self._device, None
        if device is not None:
            with contextlib.suppress(Exception):
                await device.disconnect()

    async def close(self) -> None:
        async with self._lock:
            await self._drop()


def _normalize(mac: str) -> str:
    return mac.replace("-", "").replace(":", "").upper()
