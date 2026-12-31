from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
import tomllib
from functools import partial
from types import SimpleNamespace

import httpx
import pytest

from app import __main__ as program
from app import auth, main
from app.config import Config, ensure_config
from app.config_writer import write_values

OURS = {"X-Dashboard": "1"}


class Base:
    """Stands in for Base and its sign-in service."""

    def __init__(self, *homes):
        self.homes, self.emails, self.down = homes or ("Home",), [], False

    def __call__(self, request):
        path = request.url.path
        if path.endswith("/ListLocations"):
            if self.down:
                raise httpx.ConnectError("no route")
            return httpx.Response(200, json={"locations": [{"addressId": f"id-{h}", "name": h} for h in self.homes]})
        if path.endswith("/tokens"):
            return httpx.Response(200, json={"jwt": "jwt"}, headers={"Authorization": "token-3"})
        form = httpx.QueryParams(request.content.decode())
        if path.endswith("/sign_ins"):
            if form["identifier"] != "me@example.com":
                return self.no("form_identifier_not_found")
            return httpx.Response(200, headers={"Authorization": "token-1"}, json={"response": {
                "id": "sia", "supported_first_factors": [{"strategy": "email_code", "email_address_id": "e"}]}})
        if path.endswith("/prepare_first_factor"):
            self.emails.append("me@example.com")
            return httpx.Response(200, json={})
        assert path.endswith("/attempt_first_factor") and request.headers["Authorization"] == "token-1"
        if form["code"] != "123456":
            return self.no("form_code_incorrect")
        return httpx.Response(200, headers={"Authorization": "token-2"}, json={"client": {"sessions": [{"id": "sess"}]}})

    @staticmethod
    def no(code):
        return httpx.Response(422, json={"errors": [{"code": code}]})


@pytest.fixture
def base(monkeypatch):
    stand_in = Base()
    client = partial(httpx.AsyncClient, transport=httpx.MockTransport(lambda request: stand_in(request)))
    monkeypatch.setattr(auth, "httpx", SimpleNamespace(AsyncClient=client, Response=httpx.Response))
    return stand_in


def _config(tmp_path, **changes):
    path = tmp_path / "config.toml"
    ensure_config(path)
    write_values(path, {("base", "api_url"): "http://127.0.0.1:9", ("server", "database_path"): str(tmp_path / "x.db"),
                        **{tuple(name.split("__")): value for name, value in changes.items()}})
    return Config.load(path)


def _saved(tmp_path):
    return tomllib.loads((tmp_path / "config.toml").read_text())


def _visit(config, work, start_over=lambda: None):
    app = main.make_app(config, start_over)

    async def run():
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://t") as client:
                async def post(path, **body):
                    answer = await client.post(f"/api/{path}", json=body, headers=OURS)
                    return answer.status_code, answer.json()

                async def wanted():
                    return (await client.get("/api/summary")).json()["sign_in"]

                return await work(client, post, wanted)

    return asyncio.run(run())


def test_signing_in_saves_the_login_once_and_starts_over(tmp_path, base):
    restarts = []

    async def work(client, post, wanted):
        assert await wanted() == "first"
        assert (await client.post("/api/sign-in", json={"email": "me@example.com"})).status_code == 403
        assert "no account" in (await post("sign-in", email="you@example.com"))[1]["detail"]
        assert (await post("sign-in", email="me"))[0] == 422
        status, answer = await post("sign-in", email=" me@example.com ")
        assert status == 200 and list(answer) == ["id"] and "token" not in json.dumps(answer)
        assert "just sent" in (await post("sign-in", email="me@example.com"))[1]["detail"]
        assert (await post("sign-in/code", id="guess", code="123456"))[0] == 422
        assert "not right" in (await post("sign-in/code", id=answer["id"], code="654321"))[1]["detail"]
        assert not restarts and _saved(tmp_path)["collector"]["provider"] == "mock"
        assert await post("sign-in/code", id=answer["id"], code="123 456") == (200, {"done": True})
        assert await wanted() is None
        assert (await post("sign-in", email="me@example.com"))[0] == 409

    _visit(_config(tmp_path), work, lambda: restarts.append(1))
    saved = _saved(tmp_path)
    assert saved["collector"]["provider"] == "base" and restarts == [1] and base.emails == ["me@example.com"]
    assert (saved["base"]["address_id"], saved["base"]["client_token"], saved["base"]["session_id"]) == (
        "id-Home", "token-3", "sess")


def test_a_code_is_not_wasted_when_base_fails_after_it_and_a_home_can_be_chosen(tmp_path, base):
    base.homes = ("Home", "Cabin")

    async def work(client, post, wanted):
        name = (await post("sign-in", email="me@example.com"))[1]["id"]
        base.down = True
        assert (await post("sign-in/code", id=name, code="123456"))[0] == 502
        base.down = False
        assert (await post("sign-in/code", id=name, code=""))[1] == {"homes": ["Home", "Cabin"]}
        assert (await post("sign-in/code", id=name, code="", home=1))[1] == {"done": True}

    _visit(_config(tmp_path), work)
    assert _saved(tmp_path)["base"]["address_id"] == "id-Cabin"


def test_another_home_does_not_get_into_this_history(tmp_path, base):
    async def work(client, post, wanted):
        name = (await post("sign-in", email="me@example.com"))[1]["id"]
        assert "another home" in (await post("sign-in/code", id=name, code="123456"))[1]["detail"]

    _visit(_config(tmp_path, base__address_id="id-Before"), work)
    assert _saved(tmp_path)["collector"]["provider"] == "mock"


def test_a_demo_charger_with_no_address_does_not_stop_the_real_start(tmp_path, base):
    async def work(client, post, wanted):
        name = (await post("sign-in", email="me@example.com"))[1]["id"]
        assert (await post("sign-in/code", id=name, code="123456"))[0] == 200

    _visit(_config(tmp_path, charger__enabled=True), work)
    assert _saved(tmp_path)["charger"]["enabled"] is False
    main.make_app(Config.load(tmp_path / "config.toml"))


def test_only_a_login_that_has_ended_can_be_replaced_and_the_old_one_stays_gone(tmp_path, base, monkeypatch):
    ended, made = [False], []

    class Real(main.MockProvider):
        def __init__(self, *given):
            super().__init__()
            self.keep_token = given[-1]
            made.append(self)

        async def fetch_live(self):
            if ended[0]:
                raise auth.SignInEnded("The Base sign-in has ended")
            return await super().fetch_live()

    monkeypatch.setattr(main, "BasePowerProvider", Real)
    config = _config(tmp_path, collector__provider="base", base__client_token="old", base__session_id="old",
                     base__address_id="id-Home")

    async def signed_out(client, post, wanted):
        for _ in range(1000):
            if await wanted() == "ended":
                break
            await asyncio.sleep(0.02)
        name = (await post("sign-in", email="me@example.com"))[1]["id"]
        assert (await post("sign-in/code", id=name, code="123456"))[1] == {"done": True}
        made[-1].keep_token("old, renewed")

    async def working(client, post, wanted):
        assert await wanted() is None
        assert (await post("sign-in", email="me@example.com"))[0] == 409 and not base.emails

    _visit(config, working)
    ended[0] = True
    _visit(config, signed_out)
    assert _saved(tmp_path)["base"]["client_token"] == "token-3"


def test_no_login_in_the_file_means_the_demo_and_a_public_demo_offers_none(tmp_path, base):
    async def first(client, post, wanted):
        assert await wanted() == "first"

    async def public(client, post, wanted):
        assert await wanted() is None
        assert (await post("sign-in", email="me@example.com"))[0] == 403 and not base.emails

    _visit(_config(tmp_path, collector__provider="base"), first)
    _visit(_config(tmp_path, server__public_demo=True), public)


def test_the_program_comes_back_with_real_data_by_itself(tmp_path, base, monkeypatch):
    servers = []

    class Server(program.uvicorn.Server):
        def __init__(self, *given):
            super().__init__(*given)
            servers.append(self)

    monkeypatch.setattr(program.uvicorn, "Server", Server)
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    thread = threading.Thread(target=program.run, args=(_config(tmp_path), port), daemon=True)
    thread.start()

    with httpx.Client(base_url=f"http://127.0.0.1:{port}/api", headers=OURS, timeout=30) as client:
        def until(provider):
            for _ in range(600):
                try:
                    if (health := client.get("/health").json())["provider"] == provider:
                        return health["started"]
                except httpx.HTTPError:
                    pass
                time.sleep(0.05)
            raise AssertionError(f"never became {provider}")

        before = until("mock")
        name = client.post("/sign-in", json={"email": "me@example.com"}).json()["id"]
        assert client.post("/sign-in/code", json={"id": name, "code": "123456"}).json() == {"done": True}
        assert until("base") != before
    servers[-1].should_exit = True
    thread.join(30)
    assert not thread.is_alive() and len(servers) == 2
