from __future__ import annotations

import asyncio
import time

import httpx
import pytest

from app.auth import AuthenticationError
from app.collector import Collector
from app.config import Config, ensure_config
from app.database import Database
from app.main import make_app
from app.models import Reading
from app.pace import AFTER_OUTAGE, WATCHED_FOR, Pace, retry_after


def test_slow_until_someone_looks_and_again_after_they_leave():
    pace = Pace(60, 240)
    assert pace.rate(0) == 240
    pace.saw("phone", slow=False, now=0)
    assert (pace.rate(1), pace.reason(1)) == (60, "watched") and pace.changed.is_set()
    assert pace.rate(WATCHED_FOR + 1) == 240


def test_slow_mode_does_not_count_as_watching_but_others_still_do():
    pace = Pace(60, 240)
    pace.saw("tablet", slow=True, now=0)
    assert pace.rate(0) == 240 and not pace.changed.is_set()
    pace.saw("tablet", slow=False, now=1)
    pace.saw("phone", slow=False, now=1)
    pace.saw("tablet", slow=True, now=2)
    assert pace.rate(2) == 60
    pace.saw("phone", slow=True, now=3)
    assert pace.rate(3) == 240


def test_outage_is_followed_closely_even_in_slow_mode():
    pace = Pace(60, 240)
    pace.outage(now=0)
    pace.saw("tablet", slow=True, now=1)
    assert (pace.rate(1), pace.reason(1)) == (60, "outage")
    assert pace.rate(AFTER_OUTAGE + 1) == 240


@pytest.mark.parametrize("given, kept", [((5, 10), (30, 30)), ((120, 60), (120, 120)), ((60, 9999), (60, 600))])
def test_rates_stay_within_limits(given, kept):
    pace = Pace(*given)
    assert (pace.active, pace.background) == kept


def _refused(status, **headers):
    request = httpx.Request("POST", "https://example.invalid")
    return httpx.HTTPStatusError("", request=request, response=httpx.Response(status, headers=headers, request=request))


def test_base_is_left_alone_longer_each_time_it_fails():
    waits = [retry_after(_refused(503), n, 60) for n in range(1, 9)]
    for wait, expected in zip(waits, (60, 120, 240, 480, 900, 900, 900, 900)):
        assert expected <= wait <= expected * 1.3
    assert retry_after(_refused(429, **{"Retry-After": "1800"}), 1, 60) >= 1800
    assert retry_after(httpx.ConnectError(""), 20, 60) <= 120 * 1.3
    assert retry_after(AuthenticationError(""), 20, 60) >= 3600


class Provider:
    def __init__(self, state="onGrid"):
        self.state, self.calls, self.broken = state, 0, False

    async def fetch_live(self):
        self.calls += 1
        if self.broken:
            raise _refused(503)
        return Reading(ts=1_000_000 + self.calls, state=self.state)


def _collector(tmp_path, provider, active=0.05):
    collector = Collector(provider, Database(tmp_path / "c.db"), Config())
    # Nobody waits an hour, so anything that happens was brought about by the active rate.
    collector.pace.active, collector.pace.background = active, 3600
    return collector


async def _calls(provider, count):
    """Wait for it, however slow this computer is today. Fails after 20 seconds."""
    async with asyncio.timeout(20):
        while provider.calls < count:
            await asyncio.sleep(0.01)


def test_opening_the_page_fetches_as_often_as_the_active_rate(tmp_path):
    async def run():
        provider = Provider()
        collector = _collector(tmp_path, provider)
        task = asyncio.create_task(collector._run("live"))
        await _calls(provider, 1)
        await asyncio.sleep(0.2)
        assert provider.calls == 1
        collector.pace.saw("phone", slow=False)
        await _calls(provider, 4)
        task.cancel()

    asyncio.run(run())


def test_a_reading_that_is_already_due_is_not_waited_for(tmp_path):
    async def run():
        collector = _collector(tmp_path, Provider(), active=500)
        waiting = asyncio.create_task(collector._until_due(time.monotonic() - 1000))
        await asyncio.sleep(0.1)
        assert not waiting.done()
        collector.pace.saw("phone", slow=False)
        await asyncio.wait_for(waiting, 20)

    asyncio.run(run())


def test_an_outage_found_in_the_background_speeds_it_up(tmp_path):
    async def run():
        provider = Provider("offGridOutage")
        task = asyncio.create_task(_collector(tmp_path, provider)._run("live"))
        await _calls(provider, 3)
        task.cancel()

    asyncio.run(run())


def test_someone_watching_does_not_rush_base_while_it_is_failing(tmp_path):
    async def run():
        provider = Provider()
        provider.broken = True
        collector = _collector(tmp_path, provider)
        task = asyncio.create_task(collector._run("live"))
        for _ in range(5):
            await asyncio.sleep(0.03)
            collector.pace.saw("phone", slow=False)
        task.cancel()
        return provider.calls

    assert asyncio.run(run()) == 1


def _with_client(app, work):
    async def run():
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://t") as client:
                return await work(client)

    return asyncio.run(run())


def _config(tmp_path, monkeypatch=None, **environment):
    path = tmp_path / "config.toml"
    ensure_config(path)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    config = Config.load(path)
    return Config(**{**config.__dict__, "database_path": str(tmp_path / "x.db")})


def test_the_page_and_its_cookie_set_the_rate(tmp_path):
    async def work(client):
        slow = {"Cookie": "other=1; base_power_slow_mode=1"}
        health = (await client.get("/api/health")).json()["sources"]["live"]["every"]
        tablet = (await client.get("/api/summary", headers=slow)).json()["polling"]
        phone = (await client.get("/api/summary", headers={"X-Viewer": "p"})).json()["polling"]
        return health, tablet["rate"], phone["rate"]

    assert _with_client(make_app(_config(tmp_path)), work) == (240, 240, 60)


def test_rates_changed_on_the_page_are_kept(tmp_path):
    ours = {"X-Dashboard": "1"}

    async def work(client):
        post = lambda body, headers=ours: client.post("/api/polling", json=body, headers=headers)
        return [(await post({"active": 90, "background": 300}, {})).status_code,
                (await post({"active": 5, "background": 300})).status_code,
                (await post({"active": 90, "background": 60})).json()]

    assert _with_client(make_app(_config(tmp_path)), work) == [403, 422, {"active": 90, "background": 90}]
    saved = Config.load(tmp_path / "config.toml")
    assert (saved.poll_interval_seconds, saved.background_poll_seconds) == (90, 90)


def test_rates_from_the_compose_file_cannot_be_changed_on_the_page(tmp_path, monkeypatch):
    async def work(client):
        polling = (await client.get("/api/summary")).json()["polling"]
        answer = await client.post("/api/polling", json={"active": 60, "background": 120}, headers={"X-Dashboard": "1"})
        return polling["fixed"], polling["background"], answer.status_code

    app = make_app(_config(tmp_path, monkeypatch, BACKGROUND_POLL_SECONDS="500"))
    assert _with_client(app, work) == (True, 500, 409)
