import os
from urllib.parse import quote

import httpx

DEFAULT_API_URL = "http://127.0.0.1:8000"


class APIClientError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class QueryMindClient:
    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 45.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        resolved = base_url or os.getenv("QUERYMIND_API_URL", DEFAULT_API_URL)
        self.base_url = resolved.rstrip("/")
        self.timeout = timeout
        self._transport = transport

    def _request(
        self,
        method: str,
        path: str,
        params: dict[str, object] | None = None,
        json_body: dict[str, object] | None = None,
        files: dict[str, object] | None = None,
        data: dict[str, object] | None = None,
        timeout_override: float | None = None,
    ) -> object:
        url = f"{self.base_url}{path}"
        timeout_val = timeout_override if timeout_override is not None else self.timeout
        try:
            with httpx.Client(timeout=timeout_val, transport=self._transport) as client:
                response = client.request(
                    method=method,
                    url=url,
                    params=params,
                    json=json_body,
                    files=files,
                    data=data,
                )
        except httpx.ConnectError as exc:
            raise APIClientError(
                f"Cannot reach QueryMind API at {self.base_url}. "
                "Start the FastAPI backend first."
            ) from exc
        except httpx.TimeoutException as exc:
            raise APIClientError(
                f"Request to {path} timed out after {timeout_val:.0f}s."
            ) from exc
        except httpx.HTTPError as exc:
            raise APIClientError(f"HTTP error calling {path}: {type(exc).__name__}") from exc

        if response.status_code >= 400:
            detail = self._extract_error_detail(response)
            raise APIClientError(detail, status_code=response.status_code)

        if not response.content:
            return {}
        try:
            return response.json()
        except ValueError as exc:
            raise APIClientError(
                f"Invalid JSON returned by {path}",
                status_code=response.status_code,
            ) from exc

    @staticmethod
    def _extract_error_detail(response: httpx.Response) -> str:
        try:
            payload = response.json()
            if isinstance(payload, dict) and payload.get("detail"):
                return str(payload["detail"])
        except ValueError:
            pass
        text = response.text.strip()
        return text[:300] if text else f"HTTP {response.status_code}"

    def health(self) -> dict[str, object]:
        return dict(self._request("GET", "/api/health"))

    def list_datasets(self) -> list[dict[str, object]]:
        res = self._request("GET", "/api/datasets")
        return list(res) if isinstance(res, list) else []

    def get_schema(self) -> dict[str, object]:
        return dict(self._request("GET", "/api/datasets/schema"))

    def get_dataset(self, table_name: str) -> dict[str, object]:
        encoded = quote(table_name, safe="")
        return dict(self._request("GET", f"/api/datasets/{encoded}"))

    def preview_dataset(self, table_name: str, limit: int = 25) -> dict[str, object]:
        encoded = quote(table_name, safe="")
        return dict(
            self._request("GET", f"/api/datasets/{encoded}/preview", params={"limit": limit})
        )

    def upload_dataset(
        self,
        filename: str,
        content: bytes,
        content_type: str = "application/octet-stream",
        table_name: str | None = None,
        sheet_name: str | None = None,
    ) -> dict[str, object]:
        form_data: dict[str, object] = {}
        if table_name and table_name.strip():
            form_data["table_name"] = table_name.strip()
        if sheet_name and sheet_name.strip():
            form_data["sheet_name"] = sheet_name.strip()
        files = {"file": (filename, content, content_type)}
        return dict(
            self._request("POST", "/api/datasets/upload", files=files, data=form_data)
        )

    def delete_dataset(self, table_name: str) -> dict[str, object]:
        encoded = quote(table_name, safe="")
        return dict(self._request("DELETE", f"/api/datasets/{encoded}"))

    def sync_datasets(self) -> dict[str, object]:
        return dict(self._request("POST", "/api/datasets/sync"))

    def get_providers(self) -> dict[str, object]:
        return dict(self._request("GET", "/api/sql/providers"))

    def validate_sql(
        self,
        sql_query: str,
        max_rows: int | None = None,
    ) -> dict[str, object]:
        body: dict[str, object] = {"sql_query": sql_query}
        if max_rows is not None:
            body["max_rows"] = int(max_rows)
        return dict(self._request("POST", "/api/sql/validate", json_body=body))

    def execute_sql(
        self,
        sql_query: str,
        max_rows: int | None = None,
    ) -> dict[str, object]:
        body: dict[str, object] = {"sql_query": sql_query}
        if max_rows is not None:
            body["max_rows"] = int(max_rows)
        return dict(self._request("POST", "/api/sql/execute", json_body=body))

    def get_query_history(
        self,
        limit: int = 50,
        status: str | None = None,
    ) -> dict[str, object]:
        params: dict[str, object] = {"limit": int(limit)}
        if status and status != "all":
            params["status"] = status
        return dict(self._request("GET", "/api/sql/history", params=params))

    def ask_agent(
        self,
        question: str,
        max_rows: int | None = None,
        provider: str | None = None,
        use_llm_for_analysis: bool = True,
        use_llm_for_viz: bool = False,
    ) -> dict[str, object]:
        body: dict[str, object] = {
            "question": question,
            "use_llm_for_analysis": use_llm_for_analysis,
            "use_llm_for_viz": use_llm_for_viz,
        }
        if max_rows is not None:
            body["max_rows"] = int(max_rows)
        if provider and provider != "auto":
            body["provider"] = provider
        return dict(
            self._request(
                "POST",
                "/api/agent/ask",
                json_body=body,
                timeout_override=max(self.timeout, 90.0),
            )
        )

    def list_agent_runs(
        self,
        limit: int = 50,
        status: str | None = None,
    ) -> dict[str, object]:
        params: dict[str, object] = {"limit": int(limit)}
        if status and status != "all":
            params["status"] = status
        return dict(self._request("GET", "/api/agent/runs", params=params))

    def get_agent_run(self, run_id: str) -> dict[str, object]:
        encoded = quote(run_id, safe="")
        return dict(self._request("GET", f"/api/agent/runs/{encoded}"))

    def list_tools(self) -> list[dict[str, object]]:
        res = self._request("GET", "/api/agent/tools")
        if isinstance(res, dict):
            return list(res.get("tools", []))
        return []

    def get_settings(self) -> dict[str, object]:
        return dict(self._request("GET", "/api/settings"))

    def update_settings(self, payload: dict[str, object]) -> dict[str, object]:
        return dict(self._request("PUT", "/api/settings", json_body=payload))

    def reset_settings(self) -> dict[str, object]:
        return dict(self._request("POST", "/api/settings/reset"))