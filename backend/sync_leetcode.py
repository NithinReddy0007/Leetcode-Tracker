"""Run or resume a local LeetCode history sync."""

from __future__ import annotations

import os
import sys
from datetime import date

from backend.app.config import PROJECT_ROOT, load_local_env
from backend.app.database import (
    create_database_engine,
    create_schema,
    create_session_factory,
)
from backend.app.leetcode_client import LeetCodeAPIError, LeetCodeClient
from backend.app.sync_service import SyncService


def main() -> int:
    username = input("LeetCode username: ").strip()
    if not username:
        print("Username is required.")
        return 2

    date_text = input(
        "Account start date (YYYY-MM-DD, blank to use oldest submission): "
    ).strip()
    try:
        account_start_date = date.fromisoformat(date_text) if date_text else None
    except ValueError:
        print("Enter account start date as YYYY-MM-DD.")
        return 2

    env_values = load_local_env(PROJECT_ROOT / ".env")
    session_cookie = os.environ.get("LEETCODE_SESSION") or env_values.get(
        "LEETCODE_SESSION", ""
    )
    csrf_cookie = os.environ.get("LEETCODE_CSRF") or env_values.get(
        "LEETCODE_CSRF", ""
    )
    if not session_cookie or not csrf_cookie:
        print("Set LEETCODE_SESSION and LEETCODE_CSRF in the local .env file.")
        return 2
    cookies = {"LEETCODE_SESSION": session_cookie, "csrftoken": csrf_cookie}
    timezone_name = (
        os.environ.get("LEETCODE_TIMEZONE")
        or env_values.get("LEETCODE_TIMEZONE")
        or "Asia/Kolkata"
    )

    engine = create_database_engine()
    create_schema(engine)
    try:
        with LeetCodeClient() as client:
            service = SyncService(
                create_session_factory(engine),
                client,
                cookies,
            )
            summary = service.sync(
                username,
                account_start_date=account_start_date,
                timezone_name=timezone_name,
            )
    except (LeetCodeAPIError, ValueError) as exc:
        message = str(exc)
        for secret in (session_cookie, csrf_cookie):
            message = message.replace(secret, "[redacted]")
        print(f"Sync failed: {message}")
        return 1
    finally:
        engine.dispose()

    print(
        f"Sync complete: {summary.new_submissions} new, "
        f"{summary.total_submissions} total submissions."
    )
    print(
        f"Distinct accepted problems: {summary.accepted_problems}; "
        f"profile solved count: {summary.profile_solved_count}; "
        f"match: {summary.solved_count_matches_profile}."
    )
    if not summary.solved_count_matches_profile:
        print(
            "Difference: "
            f"{summary.accepted_problems - summary.profile_solved_count} "
            "distinct accepted problems."
        )
    print(
        f"Account start date: {summary.account_start_date or 'unavailable'} "
        f"({summary.account_start_date_source or 'unknown'})."
    )
    print(f"Submission day timezone: {summary.timezone_name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
