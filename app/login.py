from __future__ import annotations

import argparse
import asyncio
from getpass import getpass

from .auth import (
    finish_email_sign_in,
    list_locations,
    start_email_sign_in,
)
from .config import Config, ensure_config
from .config_writer import write_values


async def login(config_path: str) -> None:
    ensure_config(config_path)
    config = Config.load(config_path)
    email = input("Base account email: ").strip()
    if not email:
        raise RuntimeError("An email address is required.")

    print("Requesting a verification email...")
    sign_in = await start_email_sign_in(email)
    print(f"A six-digit verification code was sent to {email}.")
    code = getpass("Verification code: ").strip()
    if not code:
        raise RuntimeError("A verification code is required.")

    result = await finish_email_sign_in(
        sign_in["sign_in_id"], sign_in["client_token"], code
    )
    locations, rotated_client_token = await list_locations(
        config.base_api_url, result["client_token"], result["session_id"]
    )
    if not locations:
        raise RuntimeError("The signed-in account has no Base locations.")

    if len(locations) == 1:
        selected = locations[0]
    else:
        print("\nBase locations:")
        for index, location in enumerate(locations, 1):
            print(f"  {index}. {location['label']} ({location['address_id']})")
        choice = input("Select location number: ").strip()
        try:
            selected = locations[int(choice) - 1]
        except (ValueError, IndexError) as exc:
            raise RuntimeError("Invalid location selection.") from exc

    write_values(
        config_path,
        {
            ("collector", "provider"): "base",
            ("base", "email"): email,
            ("base", "address_id"): selected["address_id"],
            ("base", "client_token"): rotated_client_token,
            ("base", "session_id"): result["session_id"],
        },
    )
    print(f"\nConfigured {selected['label']} for live Base polling.")
    print("Now restart the dashboard: run the start script again, or restart the container.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Sign in to Base Power")
    parser.add_argument("--config", default="config/config.toml")
    args = parser.parse_args()
    try:
        asyncio.run(login(args.config))
    except KeyboardInterrupt:
        parser.exit(1, "\nCancelled.\n")
    except Exception as exc:
        parser.exit(1, f"Login failed: {exc}\n")


if __name__ == "__main__":
    main()
