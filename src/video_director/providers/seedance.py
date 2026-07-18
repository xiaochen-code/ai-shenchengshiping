from dataclasses import dataclass

import httpx

from video_director.config import Settings
from video_director.providers.errors import (
    PermanentProviderError,
    SubmissionUnknownError,
    TransientProviderError,
)


@dataclass(frozen=True)
class SeedanceTask:
    id: str
    status: str
    video_url: str | None
    error_code: str | None
    usage_tokens: int | None = None


class SeedanceProvider:
    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self.client = client or httpx.Client(
            base_url=settings.ark_base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {settings.ark_api_key.get_secret_value()}"},
            timeout=httpx.Timeout(60, connect=15),
        )

    def create_task(self, request: dict[str, object]) -> str:
        payload = {"model": self.settings.seedance_model, **request}
        try:
            response = self.client.post("/contents/generations/tasks", json=payload)
        except httpx.ConnectError as error:
            raise TransientProviderError(str(error)) from error
        except (httpx.ReadTimeout, httpx.ReadError, httpx.RemoteProtocolError) as error:
            raise SubmissionUnknownError(str(error)) from error
        if response.status_code == 429:
            raise TransientProviderError("Seedance rate limited")
        if response.status_code >= 500:
            raise SubmissionUnknownError("Seedance submission result unknown")
        if response.is_error:
            raise PermanentProviderError(self._error_detail(response))
        return str(response.json()["id"])

    @staticmethod
    def _error_detail(response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            detail = response.text.strip() or "empty response body"
        else:
            error = body.get("error", body) if isinstance(body, dict) else body
            if isinstance(error, dict):
                code = str(error.get("code") or "unknown_error")
                message = str(error.get("message") or error)
                detail = f"{code}: {message}"
            else:
                detail = str(error)
        return f"Seedance request rejected ({response.status_code}): {detail}"

    def get_task(self, task_id: str) -> SeedanceTask:
        try:
            response = self.client.get(f"/contents/generations/tasks/{task_id}")
        except (httpx.TransportError, httpx.TimeoutException) as error:
            raise TransientProviderError(str(error)) from error
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientProviderError("Seedance query temporarily failed")
        response.raise_for_status()
        body = response.json()
        usage = body.get("usage") or {}
        return SeedanceTask(
            id=str(body["id"]),
            status=str(body["status"]),
            video_url=(body.get("content") or {}).get("video_url"),
            error_code=(body.get("error") or {}).get("code"),
            usage_tokens=(int(usage["total_tokens"]) if usage.get("total_tokens") else None),
        )
