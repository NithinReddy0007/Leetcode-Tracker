"""Probe public and cookie-authenticated LeetCode data endpoints."""

from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timezone
from typing import Any

from backend.app.config import PROJECT_ROOT, load_local_env
from backend.app.leetcode_client import LeetCodeAPIError, LeetCodeClient

PROFILE_QUERY = """
query userProfile($username: String!) {
  matchedUser(username: $username) {
    username
    profile { realName ranking reputation }
    submitStats {
      acSubmissionNum { difficulty count submissions }
      totalSubmissionNum { difficulty count submissions }
    }
  }
}
"""
RECENT_QUERY = """
query recentAcSubmissionList($username: String!, $limit: Int!) {
  recentAcSubmissionList(username: $username, limit: $limit) {
    id title titleSlug timestamp
  }
}
"""
CALENDAR_QUERY = """
query userProfileCalendar($username: String!, $year: Int) {
  matchedUser(username: $username) {
    userCalendar(year: $year) {
      activeYears streak totalActiveDays submissionCalendar
    }
  }
}
"""
ACCOUNT_START_DATE_QUERY = """
query accountStartDate($username: String!) {
  matchedUser(username: $username) {
    profile { createdAt }
  }
}
"""
PROBLEM_LIST_QUERY = """
query problemsetQuestionList($limit: Int!, $skip: Int!) {
  problemsetQuestionListV2(
    categorySlug: ""
    limit: $limit
    skip: $skip
    filters: { filterCombineType: ALL }
  ) {
    questions {
      title titleSlug difficulty paidOnly
      topicTags { name slug }
    }
  }
}
"""
FULL_HISTORY_QUERY = """
query submissionList($offset: Int!, $limit: Int!) {
  submissionList(offset: $offset, limit: $limit) {
    hasNext
    submissions { id title titleSlug statusDisplay lang timestamp }
  }
}
"""
HISTORY_PAGE_SIZE = 20

def report_check(name: str, action: Any, secrets: tuple[str, ...] = ()) -> Any:
    try:
        result = action()
    except LeetCodeAPIError as exc:
        detail = str(exc)
        for secret in secrets:
            if secret:
                detail = detail.replace(secret, "[redacted]")
        print(f"FAIL {name}: {detail}")
        return None
    print(f"PASS {name}")
    return result


def fetch_full_submission_history(
    client: LeetCodeClient,
    cookies: dict[str, str],
) -> tuple[int, int, datetime | None, datetime | None, int]:
    offset = 0
    seen_ids: set[str] = set()
    accepted_count = 0
    timestamps: list[datetime] = []
    pages = 0

    while True:
        data = client.query(
            FULL_HISTORY_QUERY,
            {"offset": offset, "limit": HISTORY_PAGE_SIZE},
            cookies=cookies,
        )
        page = data.get("submissionList")
        submissions = page.get("submissions") if isinstance(page, dict) else None
        has_next = page.get("hasNext") if isinstance(page, dict) else None
        if not isinstance(submissions, list) or not isinstance(has_next, bool):
            raise LeetCodeAPIError("Submission history response has an invalid page shape")

        pages += 1
        new_count = 0
        for submission in submissions:
            if not isinstance(submission, dict) or submission.get("id") is None:
                raise LeetCodeAPIError("Submission history page contains an invalid entry")
            submission_id = str(submission["id"])
            if submission_id in seen_ids:
                continue
            seen_ids.add(submission_id)
            new_count += 1
            if submission.get("statusDisplay") == "Accepted":
                accepted_count += 1
            try:
                timestamp = int(submission["timestamp"])
            except (KeyError, TypeError, ValueError) as exc:
                raise LeetCodeAPIError(
                    "Submission history entry contains an invalid timestamp"
                ) from exc
            timestamps.append(datetime.fromtimestamp(timestamp, timezone.utc))

        if not has_next:
            break
        if not submissions or not new_count:
            raise LeetCodeAPIError("Submission history pagination made no progress")

        offset += len(submissions)
        time.sleep(0.25)

    return (
        len(seen_ids),
        accepted_count,
        min(timestamps) if timestamps else None,
        max(timestamps) if timestamps else None,
        pages,
    )


def main() -> int:
    username = input("LeetCode username: ").strip()
    if not username:
        print("Username is required.")
        return 2

    env_values = load_local_env(PROJECT_ROOT / ".env")
    session = os.environ.get("LEETCODE_SESSION") or env_values.get("LEETCODE_SESSION", "")
    csrf = os.environ.get("LEETCODE_CSRF") or env_values.get("LEETCODE_CSRF", "")
    cookies = {"LEETCODE_SESSION": session, "csrftoken": csrf} if session and csrf else None
    secrets = (session, csrf)
    year = time.gmtime().tm_year

    with LeetCodeClient() as client:
        profile_data = report_check(
            "profile stats",
            lambda: client.query(PROFILE_QUERY, {"username": username}),
            secrets,
        )
        if profile_data is not None:
            matched = profile_data.get("matchedUser")
            if isinstance(matched, dict):
                stats = matched.get("submitStats")
                if isinstance(stats, dict):
                    def format_stats(items: Any) -> str:
                        return ", ".join(
                            f"{item.get('difficulty')}: {item.get('count')} problems / "
                            f"{item.get('submissions')} submissions"
                            for item in items
                            if isinstance(item, dict)
                        )

                    print(
                        "  accepted: "
                        + format_stats(stats.get("acSubmissionNum", []))
                    )
                    print(
                        "  all statuses: "
                        + format_stats(stats.get("totalSubmissionNum", []))
                    )
                else:
                    print("  profile stats missing")
            else:
                print("  profile does not exist or is not public")

        recent = report_check(
            "recent accepted submissions",
            lambda: client.query(RECENT_QUERY, {"username": username, "limit": 5}),
            secrets,
        )
        if recent is not None:
            submissions = recent.get("recentAcSubmissionList")
            print(f"  returned {len(submissions)} entries" if isinstance(submissions, list) else "  response shape missing")

        calendar = report_check(
            f"submission calendar ({year})",
            lambda: client.query(CALENDAR_QUERY, {"username": username, "year": year}),
            secrets,
        )
        if calendar is not None:
            matched = calendar.get("matchedUser")
            user_calendar = matched.get("userCalendar") if isinstance(matched, dict) else None
            if isinstance(user_calendar, dict):
                years = user_calendar.get("activeYears", [])
                print(f"  active years: {years}; total active days: {user_calendar.get('totalActiveDays')}")
            else:
                print("  calendar not available")

        problem_data = report_check(
            "problem list with topic tags",
            lambda: client.query(PROBLEM_LIST_QUERY, {"limit": 5, "skip": 0}),
            secrets,
        )
        if problem_data is not None:
            listing = problem_data.get("problemsetQuestionListV2")
            questions = listing.get("questions") if isinstance(listing, dict) else None
            if isinstance(questions, list):
                tagged = sum(bool(q.get("topicTags")) for q in questions if isinstance(q, dict))
                print(f"  returned {len(questions)} sample problems; {tagged} have topic tags")
            else:
                print("  problem list response shape missing")

        start_date_data = report_check(
            "account start date",
            lambda: client.query(ACCOUNT_START_DATE_QUERY, {"username": username}),
            secrets,
        )
        if start_date_data is not None:
            matched = start_date_data.get("matchedUser")
            profile = matched.get("profile") if isinstance(matched, dict) else None
            start_date = profile.get("createdAt") if isinstance(profile, dict) else None
            if start_date:
                print(f"  account start date: {start_date}")
            else:
                print("  createdAt is not provided for this account.")
        print("  Calendar active years show activity, not account creation date.")

        if cookies is None:
            print("SKIP full submission history: LEETCODE_SESSION and LEETCODE_CSRF are not both configured in .env or environment.")
        else:
            authenticated_recent = report_check(
                "authenticated recent accepted submissions",
                lambda: client.query(
                    RECENT_QUERY,
                    {"username": username, "limit": 5},
                    cookies=cookies,
                ),
                secrets,
            )
            authenticated_recent_count = None
            if authenticated_recent is not None:
                entries = authenticated_recent.get("recentAcSubmissionList")
                if isinstance(entries, list):
                    authenticated_recent_count = len(entries)
                    print(f"  returned {authenticated_recent_count} entries")

            history = report_check(
                "authenticated full submission history",
                lambda: fetch_full_submission_history(client, cookies),
                secrets,
            )
            if history is not None:
                count, accepted_count, oldest, newest, pages = history
                print(
                    f"  fetched {count} unique submissions across {pages} pages; "
                    f"{accepted_count} accepted"
                )
                print(
                    f"  oldest UTC date: {oldest.date().isoformat() if oldest else 'unavailable'}; "
                    f"newest UTC date: {newest.date().isoformat() if newest else 'unavailable'}"
                )
                public_count = (
                    len(recent["recentAcSubmissionList"])
                    if isinstance(recent, dict)
                    and isinstance(recent.get("recentAcSubmissionList"), list)
                    else None
                )
                if public_count == 0 and accepted_count:
                    if authenticated_recent_count == 0:
                        reason = "both recent-list queries returned no rows"
                    elif authenticated_recent_count is not None:
                        reason = (
                            "authenticated recent list returns rows, but public list does not"
                        )
                    else:
                        reason = "the paginated history has accepted rows, but the recent-list query does not"
                    print(
                        f"  recent-list discrepancy: {reason}; "
                        "the full-history endpoint confirms accepted submissions exist."
                    )

    return 0


if __name__ == "__main__":
    sys.exit(main())
