"""Backend-only client for verified public LeetCode endpoints."""

from __future__ import annotations

from typing import Any

import httpx

GRAPHQL_URL = "https://leetcode.com/graphql/"
QUESTION_COUNTS_QUERY = """
query allQuestionsCount {
  allQuestionsCount {
    difficulty
    count
  }
}
"""


class LeetCodeAPIError(RuntimeError):
    """Raised when LeetCode returns an HTTP or GraphQL error."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


class LeetCodeClient:
    def __init__(
        self,
        timeout: float = 20.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._http = httpx.Client(
            timeout=timeout,
            transport=transport,
            headers={
                "Content-Type": "application/json",
                "Origin": "https://leetcode.com",
                "Referer": "https://leetcode.com/",
                "User-Agent": "LeetCodeProfileTracker/0.1",
            },
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> LeetCodeClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def query(
        self,
        query: str,
        variables: dict[str, Any],
        *,
        cookies: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        headers = {}
        if cookies:
            headers["X-CSRFToken"] = cookies["csrftoken"]

        try:
            request = self._http.build_request(
                "POST",
                GRAPHQL_URL,
                json={"query": query, "variables": variables},
                cookies=cookies,
                headers=headers,
            )
            response = self._http.send(request)
        except httpx.HTTPError as exc:
            raise LeetCodeAPIError(
                f"LeetCode GraphQL request failed ({type(exc).__name__})"
            ) from exc

        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            try:
                delay = float(retry_after) if retry_after is not None else None
            except ValueError:
                delay = None
            raise LeetCodeAPIError(
                "LeetCode rate limit reached",
                status_code=429,
                retry_after=delay,
            )
        if response.status_code >= 500:
            raise LeetCodeAPIError(
                f"LeetCode returned HTTP {response.status_code}",
                status_code=response.status_code,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            if response.is_error:
                raise LeetCodeAPIError(
                    f"LeetCode returned HTTP {response.status_code} with non-JSON body",
                    status_code=response.status_code,
                ) from exc
            raise LeetCodeAPIError("LeetCode returned invalid JSON") from exc

        if not isinstance(payload, dict) or payload.get("errors"):
            errors = payload.get("errors", []) if isinstance(payload, dict) else []
            messages = [
                error.get("message", "Unknown GraphQL error")
                for error in errors
                if isinstance(error, dict)
            ]
            detail = "; ".join(messages) or "Invalid GraphQL response"
            raise LeetCodeAPIError(
                f"LeetCode GraphQL error: {detail}",
                status_code=response.status_code if response.is_error else None,
            )

        if response.is_error:
            raise LeetCodeAPIError(
                f"LeetCode returned HTTP {response.status_code}",
                status_code=response.status_code,
            )

        data = payload.get("data")
        if not isinstance(data, dict):
            raise LeetCodeAPIError("LeetCode response is missing GraphQL data")
        return data

    def get_question_counts(self) -> list[dict[str, Any]]:
        data = self.query(QUESTION_COUNTS_QUERY, {})
        counts = data.get("allQuestionsCount")
        if not isinstance(counts, list):
            raise LeetCodeAPIError("LeetCode response is missing question counts")
        return counts


