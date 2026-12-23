from datetime import datetime, timezone

import httpx
import pytest

from backend.check_leetcode_endpoints import fetch_full_submission_history
from backend.app.leetcode_client import LeetCodeAPIError, LeetCodeClient


def make_client(payload: object, status_code: int = 200) -> LeetCodeClient:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(status_code, json=payload)
    )
    return LeetCodeClient(transport=transport)


def test_question_counts_posts_graphql_query() -> None:
    client = make_client(
        {"data": {"allQuestionsCount": [{"difficulty": "Easy", "count": 1}]}}
    )
    try:
        result = client.get_question_counts()
    finally:
        client.close()

    assert result == [{"difficulty": "Easy", "count": 1}]


def test_graphql_errors_are_reported_without_response_details() -> None:
    client = make_client({"errors": [{"message": "failed"}]})
    try:
        with pytest.raises(LeetCodeAPIError, match="GraphQL error"):
            client.get_question_counts()
    finally:
        client.close()


def test_http_errors_are_reported() -> None:
    client = make_client({"message": "blocked"}, status_code=403)
    try:
        with pytest.raises(LeetCodeAPIError, match="HTTP 403"):
            client.get_question_counts()
    finally:
        client.close()


def test_http_status_survives_non_json_auth_error() -> None:
    transport = httpx.MockTransport(
        lambda _request: httpx.Response(403, text="<html>Login required</html>")
    )
    client = LeetCodeClient(transport=transport)
    try:
        with pytest.raises(LeetCodeAPIError) as error:
            client.query("query { viewer { username } }", {})
    finally:
        client.close()

    assert error.value.status_code == 403


def test_graphql_auth_error_preserves_http_status() -> None:
    client = make_client({"errors": [{"message": "Unauthorized"}]}, status_code=403)
    try:
        with pytest.raises(LeetCodeAPIError) as error:
            client.get_question_counts()
    finally:
        client.close()

    assert error.value.status_code == 403


def test_authenticated_query_sends_cookie_and_csrf_header() -> None:
    requests: list[httpx.Request] = []
    transport = httpx.MockTransport(
        lambda request: (
            requests.append(request)
            or httpx.Response(200, json={"data": {"submissionList": {}}})
        )
    )
    client = LeetCodeClient(transport=transport)
    try:
        result = client.query(
            "query submissionList { submissionList { hasNext } }",
            {},
            cookies={"LEETCODE_SESSION": "session-value", "csrftoken": "csrf-value"},
        )
    finally:
        client.close()

    assert result == {"submissionList": {}}
    assert requests[0].headers["cookie"] == (
        "LEETCODE_SESSION=session-value; csrftoken=csrf-value"
    )
    assert requests[0].headers["x-csrftoken"] == "csrf-value"


def test_full_history_paginates_and_returns_date_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.offsets: list[int] = []
            self.pages = [
                {
                    "submissionList": {
                        "hasNext": True,
                        "submissions": [
                            {
                                "id": "1",
                                "statusDisplay": "Accepted",
                                "timestamp": "1735689600",
                            }
                        ],
                    }
                },
                {
                    "submissionList": {
                        "hasNext": False,
                        "submissions": [
                            {
                                "id": "2",
                                "statusDisplay": "Wrong Answer",
                                "timestamp": "1735776000",
                            }
                        ],
                    }
                },
            ]

        def query(
            self,
            query: str,
            variables: dict[str, object],
            *,
            cookies: dict[str, str] | None = None,
        ) -> dict[str, object]:
            self.offsets.append(int(variables["offset"]))
            return self.pages.pop(0)

    client = FakeClient()
    monkeypatch.setattr("backend.check_leetcode_endpoints.time.sleep", lambda _: None)

    result = fetch_full_submission_history(
        client,
        {"LEETCODE_SESSION": "session", "csrftoken": "csrf"},
    )

    assert result == (
        2,
        1,
        datetime(2025, 1, 1, tzinfo=timezone.utc),
        datetime(2025, 1, 2, tzinfo=timezone.utc),
        2,
    )
    assert client.offsets == [0, 1]
