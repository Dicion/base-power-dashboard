"""Base sign-in through Clerk. Adapted from jerrit/ha-base-power (MIT, see NOTICE)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Any

import httpx

CLERK_DOMAIN = "https://clerk.basepowercompany.com"
CLERK_JS_VERSION = "5"
CLERK_PUBLISHABLE_KEY = (
    "pk_live_Y2xlcmsuYmFzZXBvd2VyY29tcGFueS5jb20k"
)
CLERK_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Mobile Safari/537.36"
    ),
    "x-mobile": "1",
}


class AuthenticationError(RuntimeError):
    pass


class SignInEnded(AuthenticationError):
    """Only signing in again helps."""


# What the sign-in service calls the usual trouble, in words for the page.
TROUBLE = {
    "form_identifier_not_found": "Base has no account with that email address",
    "form_param_format_invalid": "That is not an email address or code that Base accepts",
    "form_code_incorrect": "That code is not right. Check it, or send a new one",
    "verification_expired": "That code is too old. Send a new one",
    "verification_failed": "That was too many wrong codes. Send a new one",
    "too_many_requests": "Too many tries for now. Wait a few minutes, then try again",
    "user_locked": "Base has locked this account for a while after too many tries. Try again later",
}


class ClerkAuth:
    def __init__(
        self,
        client_token: str,
        session_id: str,
        on_client_token: Callable[[str], None] | None = None,
    ):
        if not client_token or not session_id:
            raise AuthenticationError(
                "Both [base].client_token and [base].session_id are required."
            )
        self.client = httpx.AsyncClient(timeout=20)
        self.client_token = client_token
        self.session_id = session_id
        self.on_client_token = on_client_token
        self.jwt: str | None = None
        self.jwt_expires_at = 0.0
        self.lock = asyncio.Lock()

    async def close(self) -> None:
        await self.client.aclose()

    async def token(self, *, force: bool = False) -> str:
        async with self.lock:
            if force or not self.jwt or time.monotonic() >= self.jwt_expires_at:
                await self._refresh()
            return self.jwt or ""

    async def _refresh(self) -> None:
        response = await self.client.post(
            _clerk_url(f"/v1/client/sessions/{self.session_id}/tokens"),
            headers={**CLERK_HEADERS, "Authorization": self.client_token},
        )
        if response.status_code != 200:
            if response.status_code in (401, 404, 422):
                raise SignInEnded("The Base sign-in has ended")
            response.raise_for_status()

        new_client_token = response.headers.get("Authorization")
        if new_client_token and new_client_token != self.client_token:
            self.client_token = new_client_token
            if self.on_client_token:
                self.on_client_token(new_client_token)

        body = response.json()
        jwt = body.get("jwt")
        if not jwt:
            raise AuthenticationError("Clerk did not return a session JWT.")
        self.jwt = str(jwt)
        self.jwt_expires_at = time.monotonic() + 50


async def start_email_sign_in(email: str) -> dict[str, str]:
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(
            _clerk_url("/v1/client/sign_ins"),
            headers={
                **CLERK_HEADERS,
                "Authorization": f"Bearer {CLERK_PUBLISHABLE_KEY}",
            },
            data={"identifier": email},
        )
        _require_status(response, "Could not start Base sign-in")
        body = response.json()
        result = _dict(body.get("response"))
        client_token = response.headers.get("Authorization") or str(
            _dict(body.get("client")).get("id", "")
        )
        email_id = ""
        for factor in result.get("supported_first_factors") or []:
            if isinstance(factor, dict) and factor.get("strategy") == "email_code":
                email_id = str(factor.get("email_address_id", ""))
                break
        sign_in_id = str(result.get("id", ""))
        if not client_token or not sign_in_id or not email_id:
            raise AuthenticationError(
                "Base did not offer email-code sign-in for this account."
            )

        prepare = await client.post(
            _clerk_url(
                f"/v1/client/sign_ins/{sign_in_id}/prepare_first_factor"
            ),
            headers={**CLERK_HEADERS, "Authorization": client_token},
            data={"strategy": "email_code", "email_address_id": email_id},
        )
        _require_status(prepare, "Could not send the Base verification email")
        return {
            "sign_in_id": sign_in_id,
            "client_token": prepare.headers.get("Authorization", client_token),
        }


async def finish_email_sign_in(
    sign_in_id: str, client_token: str, code: str
) -> dict[str, str]:
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(
            _clerk_url(
                f"/v1/client/sign_ins/{sign_in_id}/attempt_first_factor"
            ),
            headers={**CLERK_HEADERS, "Authorization": client_token},
            data={"strategy": "email_code", "code": code},
        )
        _require_status(response, "The verification code was rejected")
        body = response.json()
        sessions = _dict(body.get("client")).get("sessions") or []
        session = _dict(sessions[0]) if sessions else {}
        session_id = str(session.get("id", ""))
        if not session_id:
            raise AuthenticationError("Base sign-in did not create a session.")
        return {
            "session_id": session_id,
            "client_token": response.headers.get("Authorization", client_token),
        }


async def list_locations(
    api_url: str, client_token: str, session_id: str
) -> tuple[list[dict[str, str]], str]:
    auth = ClerkAuth(client_token, session_id)
    try:
        token = await auth.token()
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                f"{api_url.rstrip('/')}/dashboard.mobile.v2.LocationsService/ListLocations",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                json={},
            )
            _require_status(response, "Could not list Base locations")
            locations = []
            for item in response.json().get("locations") or []:
                if not isinstance(item, dict):
                    continue
                summary = _dict(item.get("summary")) or item
                address = _dict(summary.get("address"))
                address_id = (
                    item.get("addressId")
                    or summary.get("addressId")
                    or summary.get("id")
                    or item.get("id")
                )
                if address_id:
                    label = (
                        summary.get("name")
                        or summary.get("label")
                        or address.get("line1")
                        or str(address_id)
                    )
                    locations.append(
                        {"address_id": str(address_id), "label": str(label)}
                    )
            return locations, auth.client_token
    finally:
        await auth.close()


def _clerk_url(path: str) -> str:
    return (
        f"{CLERK_DOMAIN}{path}"
        f"?_is_native=1&_clerk_js_version={CLERK_JS_VERSION}"
    )


def _require_status(response: httpx.Response, message: str) -> None:
    if response.status_code == 200:
        return
    try:
        codes = [error.get("code") for error in response.json()["errors"]]
    except (ValueError, KeyError, TypeError, AttributeError):
        codes = []
    known = next((TROUBLE[code] for code in codes if code in TROUBLE), None)
    if not known and response.status_code == 429:
        known = TROUBLE["too_many_requests"]
    raise AuthenticationError(known or f"{message}: HTTP {response.status_code}")


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}

