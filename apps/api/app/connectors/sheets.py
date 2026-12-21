"""Real Google Sheets API v4 REST connector."""

from __future__ import annotations

import time
from collections.abc import Callable
from urllib.parse import quote

import httpx

from apps.api.app.connectors.base import SheetsConnector
from apps.api.app.connectors.http_helpers import request_once, request_with_retry
from apps.api.app.connectors.models import (
    ReadSheetInput,
    ReadSheetOutput,
    UpdateCellsInput,
    UpdateCellsOutput,
)

SHEETS_BASE_URL = "https://sheets.googleapis.com/v4/spreadsheets"


class GoogleSheetsConnector(SheetsConnector):
    """Sheets connector using Google Sheets REST API v4 with strict limits."""

    def __init__(
        self,
        *,
        access_token: str,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 15.0,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._headers = {"Authorization": f"Bearer {access_token}"}
        self._client = http_client or httpx.Client(timeout=timeout_seconds)
        self._timeout = timeout_seconds
        self._sleep_fn = sleep_fn

    def read_sheet(self, data: ReadSheetInput) -> ReadSheetOutput:
        encoded_range = quote(data.cell_range, safe="!:$'")
        url = f"{SHEETS_BASE_URL}/{quote(data.spreadsheet_id, safe='')}/values/{encoded_range}"
        response = request_with_retry(
            self._client,
            "GET",
            url,
            headers=self._headers,
            params={"majorDimension": "ROWS", "valueRenderOption": "FORMATTED_VALUE"},
            timeout_seconds=self._timeout,
            sleep_fn=self._sleep_fn,
        )
        body = response.json()
        raw_rows = body.get("values", [])
        rows = [[str(cell) for cell in row] for row in raw_rows]
        truncated = len(rows) > data.max_rows
        return ReadSheetOutput(
            spreadsheet_id=data.spreadsheet_id,
            cell_range=str(body.get("range", data.cell_range)),
            rows=rows[: data.max_rows],
            truncated=truncated,
        )

    def update_cells(self, data: UpdateCellsInput) -> UpdateCellsOutput:
        encoded_range = quote(data.cell_range, safe="!:$'")
        url = f"{SHEETS_BASE_URL}/{quote(data.spreadsheet_id, safe='')}/values/{encoded_range}"
        # Use RAW so Google Sheets stores literal text instead of evaluating formulas.
        response = request_once(
            self._client,
            "PUT",
            url,
            headers=self._headers,
            params={"valueInputOption": "RAW"},
            json_body={
                "range": data.cell_range,
                "majorDimension": "ROWS",
                "values": data.values,
            },
            timeout_seconds=self._timeout,
        )
        body = response.json()
        return UpdateCellsOutput(
            spreadsheet_id=data.spreadsheet_id,
            updated_range=str(body.get("updatedRange", data.cell_range)),
            updated_cells=int(body.get("updatedCells", 0)),
        )
