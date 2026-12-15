"""Pause and vacation: switch timed automations off for a while, and back on.

Pauses are kept in Hometable's own storage. When one starts, Hometable turns
the affected automations off and remembers which ones it switched off; when it
ends, it turns exactly those back on. Automations that were already off stay
off, and one you switch on by hand during a pause is left alone. The same
check runs at start-up, so a restart in the middle of a pause is harmless.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
import logging
import secrets
from typing import Any

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

STORAGE_KEY = DOMAIN
STORAGE_VERSION = 1
ALL = "all"
VACATION_ID = "vacation"
MAX_PAUSES = 50
MAX_DAYS_AHEAD = 400


def day_start(day: date) -> datetime:
    """Local midnight at the start of a day, in Home Assistant's time zone."""
    return dt_util.as_utc(datetime.combine(day, time.min, tzinfo=dt_util.get_default_time_zone()))


class TooManyPauses(Exception):
    """There are already as many pauses as Hometable keeps."""


class PauseManager:
    """Keeps pauses, and the automations they switched off, in step."""

    def __init__(
        self,
        hass: HomeAssistant,
        timed_entities: Callable[[], list[str]],
        on_start: Callable[[list[str]], Any] | None = None,
    ) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._timed_entities = timed_entities
        self._on_start = on_start
        self.pauses: list[dict[str, Any]] = []
        self.paused_by_us: dict[str, str] = {}
        # Already off when their pause began: left alone, even if switched on by hand.
        self.left_off: dict[str, str] = {}
        self._lock = asyncio.Lock()
        self._unsub: CALLBACK_TYPE | None = None
        self._listeners: list[Callable[[], None]] = []

    # -- storage -------------------------------------------------------------

    async def async_load(self) -> None:
        """Read the stored pauses. Call async_reconcile once automations are loaded."""
        data = await self._store.async_load() or {}
        self.pauses = [p for p in data.get("pauses", []) if isinstance(p, dict)]
        self.paused_by_us = dict(data.get("paused_by_us", {}))
        self.left_off = dict(data.get("left_off", {}))

    def _data(self) -> dict[str, Any]:
        return {"pauses": self.pauses, "paused_by_us": self.paused_by_us, "left_off": self.left_off}

    def _save(self) -> None:
        self._store.async_delay_save(self._data, 1)

    async def async_flush(self) -> None:
        """Write now (the delayed save may not have run yet)."""
        await self._store.async_save(self._data())

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    # -- queries -------------------------------------------------------------

    @staticmethod
    def _bounds(pause: dict[str, Any]) -> tuple[datetime, datetime | None]:
        start = dt_util.parse_datetime(pause["start"])
        end = dt_util.parse_datetime(pause["end"]) if pause.get("end") else None
        return start, end

    def active(self, now: datetime | None = None) -> list[dict[str, Any]]:
        now = now or dt_util.utcnow()
        result = []
        for pause in self.pauses:
            start, end = self._bounds(pause)
            if start <= now and (end is None or now < end):
                result.append(pause)
        return result

    def covers(self, entity_id: str, moment: datetime) -> bool:
        """True if a pause stops this automation at that moment."""
        for pause in self.pauses:
            start, end = self._bounds(pause)
            if start <= moment and (end is None or moment < end) and self._targets(pause, entity_id):
                return True
        return False

    @staticmethod
    def _targets(pause: dict[str, Any], entity_id: str) -> bool:
        if entity_id in pause.get("except", []):
            return False
        return pause["targets"] == ALL or entity_id in pause["targets"]

    def paused_until(self, entity_id: str) -> str | None:
        """When Hometable will switch this automation back on, if it switched it off."""
        if entity_id not in self.paused_by_us:
            return None
        ends = [self._bounds(p)[1] for p in self.active() if self._targets(p, entity_id)]
        if not ends:
            return None
        if any(end is None for end in ends):
            return "indefinite"
        return max(ends).isoformat()

    @property
    def vacation_on(self) -> bool:
        return any(p["id"] == VACATION_ID for p in self.active())

    # -- changes -------------------------------------------------------------

    async def async_set(
        self,
        targets: list[str] | str,
        start: datetime,
        end: datetime | None,
        reason: str = "",
        reset: bool = True,
        pause_id: str | None = None,
    ) -> dict[str, Any]:
        pause_id = pause_id or secrets.token_hex(4)
        pause = {
            "id": pause_id,
            "targets": ALL if targets == ALL else sorted(set(targets)),
            "start": start.isoformat(),
            "end": end.isoformat() if end else None,
            "reason": reason,
            "reset": reset,
        }
        others = [p for p in self.pauses if p["id"] != pause_id]
        if len(others) >= MAX_PAUSES:
            raise TooManyPauses
        self.pauses = [*others, pause]
        await self.async_reconcile()
        return pause

    async def async_delete(self, pause_id: str) -> bool:
        before = len(self.pauses)
        self.pauses = [p for p in self.pauses if p["id"] != pause_id]
        if len(self.pauses) == before:
            return False
        await self.async_reconcile()
        return True

    async def async_release(self, entity_id: str) -> None:
        """Take one automation out of the pauses running now, and switch it back on."""
        for pause in self.active():
            if not self._targets(pause, entity_id):
                continue
            if pause["targets"] == ALL:
                pause["except"] = sorted({*pause.get("except", []), entity_id})
            else:
                pause["targets"] = [e for e in pause["targets"] if e != entity_id]
        self.pauses = [p for p in self.pauses if p["targets"]]
        await self.async_reconcile()

    async def async_set_vacation(self, on: bool) -> None:
        if on:
            await self.async_set(ALL, dt_util.utcnow(), None, pause_id=VACATION_ID)
        else:
            await self.async_delete(VACATION_ID)

    async def async_reconcile(self, _now: datetime | None = None) -> None:
        """Switch automations off and on so they match the pauses right now."""
        # One at a time: two overlapping runs could each think the other's
        # automation is theirs and strand it switched off.
        async with self._lock:
            await self._reconcile()

    async def _reconcile(self) -> None:
        now = dt_util.utcnow()
        # Finished pauses are forgotten.
        self.pauses = [p for p in self.pauses if (end := self._bounds(p)[1]) is None or end > now]
        active = self.active(now)
        active_ids = {p["id"] for p in active}
        wanted: dict[str, str] = {}
        timed = None
        for pause in active:
            if pause["targets"] == ALL:
                timed = timed if timed is not None else self._timed_entities()
                # Keep what this pause already switched off, even if it is not
                # loaded yet (right after a restart).
                ids = [*timed, *(e for e, pid in self.paused_by_us.items() if pid == pause["id"])]
            else:
                ids = pause["targets"]
            for entity_id in ids:
                if entity_id not in pause.get("except", []):
                    wanted.setdefault(entity_id, pause["id"])

        to_off = []
        for entity_id, pause_id in wanted.items():
            if entity_id in self.paused_by_us:
                if self.paused_by_us[entity_id] not in active_ids:
                    self.paused_by_us[entity_id] = pause_id  # handed over to another pause
                continue  # already ours; a manual switch-on during the pause is respected
            if entity_id in self.left_off:
                continue  # was off when the pause began; what happens to it now is up to you
            state = self.hass.states.get(entity_id)
            if state is not None and state.state == STATE_ON:
                to_off.append(entity_id)
                self.paused_by_us[entity_id] = pause_id
            elif state is not None and state.state != STATE_UNAVAILABLE:
                self.left_off[entity_id] = pause_id
        self.left_off = {e: pid for e, pid in self.left_off.items() if e in wanted}
        # Switched back on: whatever no running pause wants off any more. One that
        # is unavailable right now is kept, and switched on at a later check.
        to_on = []
        for entity_id in [e for e in self.paused_by_us if e not in wanted]:
            state = self.hass.states.get(entity_id)
            if state is not None and state.state == STATE_UNAVAILABLE:
                continue
            del self.paused_by_us[entity_id]
            if state is not None:
                to_on.append(entity_id)

        if to_off:
            resets = [
                e for e in to_off
                if next((p for p in active if p["id"] == wanted[e]), {}).get("reset", True)
            ]
            if resets and self._on_start is not None:
                # Running schedules would otherwise keep their devices on through the pause.
                try:
                    await self._on_start(resets)
                except Exception:  # noqa: BLE001 - a failed reset must not stop the pause
                    _LOGGER.exception("Could not set devices to their default state")
            await self._call("turn_off", to_off)
        if to_on:
            await self._call("turn_on", to_on)
        self._save()
        self._schedule_next(now)
        for listener in list(self._listeners):
            listener()

    async def _call(self, service: str, entity_ids: list[str]) -> None:
        try:
            await self.hass.services.async_call(
                "automation", service, {"entity_id": entity_ids}, blocking=True
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Could not %s %s", service, entity_ids)

    def _schedule_next(self, now: datetime) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        moments = []
        for pause in self.pauses:
            start, end = self._bounds(pause)
            moments.extend(m for m in (start, end) if m is not None and m > now)
        if moments:
            self._unsub = async_track_point_in_utc_time(
                self.hass, self._fire, min(moments) + timedelta(seconds=1)
            )

    @callback
    def _fire(self, now: datetime) -> None:
        self._unsub = None
        self.hass.async_create_task(self.async_reconcile(now))

    @callback
    def async_unload(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None

    async def async_remove(self) -> None:
        """Hometable is being removed: switch back on what it switched off, forget the rest."""
        async with self._lock:
            self.async_unload()
            if self.paused_by_us:
                await self._call("turn_on", list(self.paused_by_us))
            self.pauses, self.paused_by_us, self.left_off = [], {}, {}
            await self._store.async_remove()

    def as_list(self) -> list[dict[str, Any]]:
        return [dict(p) for p in sorted(self.pauses, key=lambda p: p["start"])]
