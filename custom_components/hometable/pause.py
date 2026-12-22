"""Pause and vacation: switch timed automations off for a while, and back on.

Pauses are kept in Hometable's own storage. When one starts, Hometable turns
the affected automations off and remembers which ones it switched off; when it
ends, it turns exactly those back on. Automations that were already off stay
off, and one you switch on by hand during a pause is taken out of it. The same
check runs whenever automations have been loaded, so neither a restart nor an
edit in the middle of a pause sets anything going.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from typing import Any

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_state_change_event,
)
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
        # Already off when their pause began, so they stay off when it ends.
        self.left_off: dict[str, str] = {}
        self._lock = asyncio.Lock()
        self._unsub: CALLBACK_TYPE | None = None
        self._unwatch: CALLBACK_TYPE | None = None
        self._listeners: list[Callable[[], None]] = []

    # -- storage -------------------------------------------------------------

    async def async_load(self) -> None:
        """Read the stored pauses. Call async_reconcile(loaded=True) once automations are loaded."""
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

    def windows(self, entity_id: str) -> list[tuple[datetime, datetime | None]]:
        """When pauses stop this automation, as (start, end)."""
        return [self._bounds(p) for p in self.pauses if self._targets(p, entity_id)]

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
        if len(others) >= MAX_PAUSES and pause_id != VACATION_ID:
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
        if not on:
            await self.async_delete(VACATION_ID)
        elif not self.vacation_on:  # switching it on twice keeps what was resumed since
            await self.async_set(ALL, dt_util.utcnow(), None, pause_id=VACATION_ID)

    async def async_reconcile(self, _now: datetime | None = None, *, loaded: bool = False) -> None:
        """Switch automations off and on so they match the pauses right now.

        ``loaded`` means that Home Assistant has just loaded automations.
        """
        # One at a time: two overlapping runs could each think the other's
        # automation is theirs and strand it switched off.
        async with self._lock:
            await self._reconcile(loaded)

    async def _reconcile(self, loaded: bool) -> None:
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
        back_on = []
        for entity_id, pause_id in wanted.items():
            state = self.hass.states.get(entity_id)
            is_on = state is not None and state.state == STATE_ON
            if entity_id in self.paused_by_us:
                if self.paused_by_us[entity_id] not in active_ids:
                    self.paused_by_us[entity_id] = pause_id  # handed over to another pause
                # Home Assistant may load it switched on: "initial_state: true", or a
                # power cut before it had saved that the automation was off.
                if loaded and is_on:
                    back_on.append(entity_id)
            elif is_on:
                to_off.append(entity_id)
                self.paused_by_us[entity_id] = pause_id
                self.left_off.pop(entity_id, None)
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
                except Exception:
                    _LOGGER.exception("Could not set devices to their default state")
        if to_off or back_on:
            await self._call("turn_off", [*to_off, *back_on])
        if to_on:
            await self._call("turn_on", to_on)
        self._save()
        self._schedule_next(now)
        self._watch()
        for listener in list(self._listeners):
            listener()

    async def _call(self, service: str, entity_ids: list[str]) -> None:
        try:
            await self.hass.services.async_call(
                "automation", service, {"entity_id": entity_ids}, blocking=True
            )
        except Exception:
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

    def _watch(self) -> None:
        """Notice when an automation that a pause keeps off is switched on by hand."""
        if self._unwatch:
            self._unwatch()
            self._unwatch = None
        if kept_off := [*self.paused_by_us, *self.left_off]:
            self._unwatch = async_track_state_change_event(self.hass, kept_off, self._switched)

    @callback
    def _switched(self, event: Event[EventStateChangedData]) -> None:
        entity_id = event.data["entity_id"]
        old, new = event.data["old_state"], event.data["new_state"]
        # Hometable forgets an automation before it switches it back on itself.
        if entity_id not in self.paused_by_us and entity_id not in self.left_off:
            return
        if old and new and old.state == STATE_OFF and new.state == STATE_ON:
            self.hass.async_create_task(self.async_release(entity_id))

    @callback
    def async_unload(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        if self._unwatch:
            self._unwatch()
            self._unwatch = None

    async def async_suspend(self) -> None:
        """Hometable stops running: switch back on what it switched off, but keep the pauses."""
        async with self._lock:
            self.async_unload()
            if self.paused_by_us:
                await self._call("turn_on", list(self.paused_by_us))
            self.paused_by_us, self.left_off = {}, {}
            await self.async_flush()

    async def async_remove(self) -> None:
        """Hometable is being removed: end its pauses and forget them."""
        await self.async_suspend()
        self.pauses = []
        await self._store.async_remove()

    def as_list(self) -> list[dict[str, Any]]:
        return [dict(p) for p in sorted(self.pauses, key=lambda p: p["start"])]
