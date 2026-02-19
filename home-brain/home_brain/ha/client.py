"""Async Home Assistant REST API client."""

import logging
import os
from datetime import datetime

import aiohttp

log = logging.getLogger(__name__)


class HAClient:
    """Async wrapper for Home Assistant REST API.

    In HA addon context: uses SUPERVISOR_TOKEN + http://supervisor/core/api/
    For local dev: uses HA_URL + HA_TOKEN env vars.
    """

    def __init__(self) -> None:
        token = os.environ.get("SUPERVISOR_TOKEN")
        if token:
            self.base_url = "http://supervisor/core/api"
            self.headers = {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            }
        else:
            url = os.environ.get("HA_URL", "http://localhost:8123").rstrip("/")
            token = os.environ.get("HA_TOKEN", "")
            self.base_url = f"{url}/api"
            self.headers = {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            }
        self._session: aiohttp.ClientSession | None = None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(headers=self.headers)
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def get_state(self, entity_id: str) -> dict | None:
        """Get the state of a single entity."""
        session = await self._get_session()
        url = f"{self.base_url}/states/{entity_id}"
        try:
            async with session.get(url) as resp:
                if resp.status == 200:
                    return await resp.json()
                log.warning("Failed to get state for %s: HTTP %d", entity_id, resp.status)
                return None
        except aiohttp.ClientError as e:
            log.warning("Failed to get state for %s: %s", entity_id, e)
            return None

    async def get_all_states(self) -> dict[str, dict]:
        """Get all entity states in a single request. Returns {entity_id: state_dict}."""
        session = await self._get_session()
        url = f"{self.base_url}/states"
        try:
            async with session.get(url) as resp:
                if resp.status != 200:
                    log.warning("Failed to get all states: HTTP %d", resp.status)
                    return {}
                states = await resp.json()
                return {s["entity_id"]: s for s in states}
        except aiohttp.ClientError as e:
            log.warning("Failed to get all states: %s", e)
            return {}

    async def call_service(self, domain: str, service: str, data: dict) -> bool:
        """Call a Home Assistant service."""
        session = await self._get_session()
        url = f"{self.base_url}/services/{domain}/{service}"
        try:
            async with session.post(url, json=data) as resp:
                if resp.status == 200:
                    return True
                log.warning(
                    "Service call %s.%s failed: HTTP %d", domain, service, resp.status
                )
                return False
        except aiohttp.ClientError as e:
            log.warning("Service call %s.%s failed: %s", domain, service, e)
            return False

    async def set_offset(self, entity_id: str, value: float) -> bool:
        """Set the heating curve offset.

        Tries climate.set_temperature first (for climate entities),
        falls back to number.set_value for number entities.
        """
        domain = entity_id.split(".")[0]
        if domain == "climate":
            return await self.call_service(
                "climate",
                "set_temperature",
                {"entity_id": entity_id, "temperature": value},
            )
        elif domain == "number":
            return await self.call_service(
                "number",
                "set_value",
                {"entity_id": entity_id, "value": value},
            )
        else:
            log.error("Unknown domain for offset entity: %s", entity_id)
            return False

    async def get_history(
        self,
        entity_ids: list[str],
        start: datetime,
        end: datetime | None = None,
    ) -> dict[str, list[tuple[float, float]]]:
        """Fetch history for multiple entities. Returns {entity_id: [(timestamp_s, value), ...]}.

        Uses HA REST API: GET /api/history/period/<start>?filter_entity_id=...&end_time=...
        Only numeric states are included; 'unknown'/'unavailable' are skipped.
        """
        session = await self._get_session()
        start_iso = start.isoformat()
        entity_filter = ",".join(entity_ids)
        url = f"{self.base_url}/history/period/{start_iso}?filter_entity_id={entity_filter}&minimal_response&significant_changes_only=0"
        if end:
            url += f"&end_time={end.isoformat()}"

        try:
            async with session.get(url) as resp:
                if resp.status != 200:
                    log.warning("Failed to get history: HTTP %d", resp.status)
                    return {}
                data = await resp.json()
        except aiohttp.ClientError as e:
            log.warning("Failed to get history: %s", e)
            return {}

        result: dict[str, list[tuple[float, float]]] = {}
        for entity_history in data:
            if not entity_history:
                continue
            entity_id = entity_history[0].get("entity_id", "")
            points: list[tuple[float, float]] = []
            for entry in entity_history:
                state_val = entry.get("state", "")
                if state_val in ("unknown", "unavailable", ""):
                    continue
                try:
                    val = float(state_val)
                except (ValueError, TypeError):
                    continue
                # Parse last_changed timestamp
                lc = entry.get("last_changed", "")
                if not lc:
                    continue
                try:
                    ts = datetime.fromisoformat(lc).timestamp()
                except ValueError:
                    continue
                points.append((ts, val))
            if points:
                result[entity_id] = points
        return result

    async def set_sensor_state(
        self, entity_id: str, state: str, attributes: dict | None = None
    ) -> bool:
        """Set the state of a sensor entity (for diagnostics publishing)."""
        session = await self._get_session()
        url = f"{self.base_url}/states/{entity_id}"
        payload: dict = {"state": state}
        if attributes:
            payload["attributes"] = attributes
        try:
            async with session.post(url, json=payload) as resp:
                return resp.status in (200, 201)
        except aiohttp.ClientError as e:
            log.warning("Failed to set sensor state %s: %s", entity_id, e)
            return False
