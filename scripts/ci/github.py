import json
import os
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


def output(name: str, value: str | bool | list[Any]) -> None:
    rendered = value if isinstance(value, str) else json.dumps(value, separators=(",", ":"))
    if "\n" in rendered or "\r" in rendered:
        raise ValueError("Workflow outputs must be single-line values")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as handle:
        handle.write(f"{name}={rendered}\n")


class GitHub:
    def __init__(self) -> None:
        self.repository = os.environ["GITHUB_REPOSITORY"]
        self.server = os.environ["GITHUB_SERVER_URL"]
        self.api_url = os.environ["GITHUB_API_URL"].rstrip("/")
        if not self.api_url.startswith("https://"):
            raise ValueError("GitHub API must use HTTPS")
        self.run_id = os.environ["GITHUB_RUN_ID"]
        self.run_url = f"{self.server}/{self.repository}/actions/runs/{self.run_id}"
        self.event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
        self.opener = build_opener(NoRedirect())

    def request(self, endpoint: str, method: str = "GET", data: dict[str, Any] | None = None) -> Any:
        if not endpoint.startswith("/") or endpoint.startswith("//"):
            raise ValueError("Expected a relative GitHub API endpoint")
        request = Request(
            self.api_url + endpoint,
            data=None if data is None else json.dumps(data).encode(),
            method=method,
            headers={
                "Authorization": f"Bearer {os.environ['GH_TOKEN']}",
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        try:
            with self.opener.open(request, timeout=30) as response:
                body = response.read(16 * 1024 * 1024 + 1)
                if len(body) > 16 * 1024 * 1024:
                    raise ValueError("GitHub response exceeds the safety limit")
                return json.loads(body) if body else None
        except HTTPError as error:
            details = [f"HTTP {error.code}"]
            if error.headers:
                for header, label in (
                    ("X-RateLimit-Remaining", "remaining"),
                    ("X-RateLimit-Reset", "reset"),
                    ("Retry-After", "retry-after"),
                ):
                    value = error.headers.get(header, "")
                    if value.isascii() and value.isdecimal() and len(value) <= 12:
                        details.append(f"{label}={value}")
            if error.fp is not None:
                try:
                    body = json.loads(error.read(4096))
                except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                    body = None
                message = body.get("message", "") if isinstance(body, dict) else ""
                if isinstance(message, str):
                    if "secondary rate limit" in message.lower():
                        details.append("secondary rate limit")
                    elif message.startswith("API rate limit exceeded"):
                        details.append("primary rate limit")
                    elif message == "Resource not accessible by integration":
                        details.append("resource not accessible by integration")
            raise RuntimeError(f"GitHub API {method} {endpoint.split('?')[0]} failed ({', '.join(details)})") from error
        except URLError as error:
            raise RuntimeError(f"GitHub API {method} {endpoint.split('?')[0]} failed") from error

    def repo(self, endpoint: str, method: str = "GET", data: dict[str, Any] | None = None) -> Any:
        return self.request(f"/repos/{self.repository}/{endpoint}", method, data)

    def pages(self, endpoint: str) -> list[dict[str, Any]]:
        result = []
        separator = "&" if "?" in endpoint else "?"
        for page in range(1, 101):
            batch = self.repo(endpoint + separator + urlencode({"per_page": 100, "page": page}))
            if not isinstance(batch, list):
                raise ValueError("Expected a paginated GitHub list")
            result.extend(batch)
            if len(batch) < 100:
                return result
        raise ValueError("GitHub pagination limit exceeded; manual review required")

    def pull_request(self, number: int) -> dict[str, Any]:
        result = self.repo(f"pulls/{number}")
        if not isinstance(result, dict):
            raise ValueError("Invalid pull request response")
        return result

    def status(self, sha: str, context: str, state: str, description: str) -> None:
        self.repo(
            f"statuses/{sha}",
            "POST",
            {"context": context, "state": state, "description": description, "target_url": self.run_url},
        )

    def review_state(self, number: int) -> dict[str, Any]:
        owner, name = self.repository.split("/")
        result = self.request(
            "/graphql",
            "POST",
            {
                "query": """
                query($owner:String!,$name:String!,$number:Int!) {
                  repository(owner:$owner,name:$name) {
                    pullRequest(number:$number) { reviewDecision autoMergeRequest { enabledAt } }
                  }
                }
                """,
                "variables": {"owner": owner, "name": name, "number": number},
            },
        )
        if result.get("errors"):
            raise RuntimeError("GitHub could not determine the pull request review state")
        review = result["data"]["repository"]["pullRequest"]
        if not isinstance(review, dict):
            raise ValueError("Invalid review-state response")
        return review
