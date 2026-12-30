"""Signing in to Amazon Cognito, which Emporia uses.

The password itself is never sent. This is Cognito's SRP exchange, written out because
Amazon's own library is many times the size of this whole dashboard.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from .base import ChargerError, LoginRefused

# The 3072-bit group from RFC 3526, which Cognito always uses.
N = int(
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B139B22514A08798E3404DD"
    "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F"
    "83655D23DCA3AD961C62F356208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
    "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF6955817183995497CEA956AE515D2261898FA0510"
    "15728E5A8AAAC42DAD33170D04507A33A85521ABDF1CBA64ECFB850458DBEF0A8AEA71575D060C7DB3970F85A6E1E4C7"
    "ABF5AE8CDB0933D71E8C94E04A25619DCEE3D2261AD2EE6BF12FFA06D98A0864D87602733EC86A64521F2B18177B200C"
    "BBE117577A615D6C770988C0BAD946E208E24FA074E5AB3143DB5BFCE0FD108E4B82D120A93AD2CAFFFFFFFFFFFFFFFF", 16)
G = 2
DAYS = "Mon Tue Wed Thu Fri Sat Sun".split()
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def _bytes(value: int) -> bytes:
    """Big-endian, with a zero in front if the first bit would be set."""
    return value.to_bytes(value.bit_length() // 8 + 1, "big")


def _hash(*parts: bytes) -> bytes:
    return hashlib.sha256(b"".join(parts)).digest()


def _number(raw: bytes) -> int:
    return int.from_bytes(raw, "big")


def prove(pool: str, password: str, challenge: dict[str, str], secret: int, now: datetime) -> dict[str, str]:
    """The answer that shows we know the password. `secret` is what our half was made from."""
    name, user = pool.split("_")[1], challenge["USER_ID_FOR_SRP"]
    ours, theirs = pow(G, secret, N), int(challenge["SRP_B"], 16)
    if theirs % N == 0:
        raise ChargerError("The sign-in service sent something that cannot be right")
    k = _number(_hash(_bytes(N), _bytes(G)))
    u = _number(_hash(_bytes(ours), _bytes(theirs)))
    x = _number(_hash(_bytes(int(challenge["SALT"], 16)), _hash(f"{name}{user}:{password}".encode())))
    shared = pow(theirs - k * pow(G, x, N), secret + u * x, N)
    key = hmac.digest(_bytes(u), _bytes(shared), "sha256")
    key = hmac.digest(key, b"Caldera Derived Key\x01", "sha256")[:16]
    stamp = f"{DAYS[now.weekday()]} {MONTHS[now.month - 1]} {now.day} {now:%H:%M:%S} UTC {now.year}"
    signed = f"{name}{user}".encode() + base64.b64decode(challenge["SECRET_BLOCK"]) + stamp.encode()
    return {
        "TIMESTAMP": stamp,
        "USERNAME": challenge.get("USERNAME", user),
        "PASSWORD_CLAIM_SECRET_BLOCK": challenge["SECRET_BLOCK"],
        "PASSWORD_CLAIM_SIGNATURE": base64.b64encode(hmac.digest(key, signed, "sha256")).decode(),
    }


class SignIn:
    """Keeps one sign-in going. Nothing is saved, so a restart signs in again."""

    def __init__(self, client: httpx.AsyncClient, pool: str, app: str, username: str, password: str, who: str):
        self.client, self.pool, self.app = client, pool, app
        self.username, self.password, self.who = username, password, who
        self._id = self._refresh = ""
        self._expires = 0.0

    async def token(self, renew: bool = False) -> str:
        if renew or not self._id or time.monotonic() >= self._expires:
            await self._renew()
        return self._id

    async def _renew(self) -> None:
        refresh, self._id, self._refresh = self._refresh, "", ""
        if refresh:
            try:
                answer = await self._ask("InitiateAuth", {
                    "AuthFlow": "REFRESH_TOKEN_AUTH", "AuthParameters": {"REFRESH_TOKEN": refresh}})
                self._keep(answer, refresh)
                return
            except LoginRefused:
                pass  # Too old. Sign in again.
        secret = secrets.randbits(1024) | 1 << 1023
        challenge = await self._ask("InitiateAuth", {
            "AuthFlow": "USER_SRP_AUTH",
            "AuthParameters": {"USERNAME": self.username, "SRP_A": f"{pow(G, secret, N):x}"}})
        answer = challenge
        if challenge.get("ChallengeName") == "PASSWORD_VERIFIER":
            try:
                proof = prove(self.pool, self.password, challenge["ChallengeParameters"], secret,
                              datetime.now(timezone.utc))
            except (KeyError, ValueError):
                raise ChargerError(f"{self.who} answered the sign-in in an unexpected way") from None
            answer = await self._ask("RespondToAuthChallenge", {
                "ChallengeName": "PASSWORD_VERIFIER", "ChallengeResponses": proof})
        self._keep(answer, "")

    def _keep(self, answer: dict[str, Any], refresh: str) -> None:
        got = answer.get("AuthenticationResult") or {}
        if not got.get("IdToken"):
            # Such as a second step by text message, or a password that must be changed.
            raise LoginRefused(f"{self.who} wants another step to sign in, which this dashboard cannot do")
        self._id, self._refresh = got["IdToken"], got.get("RefreshToken") or refresh
        self._expires = time.monotonic() + max(60, (got.get("ExpiresIn") or 3600) - 300)

    async def _ask(self, action: str, body: dict[str, Any]) -> dict[str, Any]:
        response = await self.client.post(
            f"https://cognito-idp.{self.pool.split('_')[0]}.amazonaws.com/",
            json={"ClientId": self.app, **body},
            headers={"Content-Type": "application/x-amz-json-1.1",
                     "X-Amz-Target": f"AWSCognitoIdentityProviderService.{action}"})
        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.status_code == 400:
            kind = str(data.get("__type", "")).rsplit("#", 1)[-1]
            if kind in ("NotAuthorizedException", "UserNotFoundException"):
                raise LoginRefused(f"{self.who} did not accept the email and password")
            if kind == "PasswordResetRequiredException":
                raise LoginRefused(f"{self.who} wants you to choose a new password first")
        response.raise_for_status()
        return data
