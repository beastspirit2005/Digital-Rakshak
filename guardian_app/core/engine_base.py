"""Guardian Engine Base Contract."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


class GuardianEngineBase(ABC):
    ENGINE_NAME: str = "unknown"
    ENGINE_VERSION: str = "1.0.0"
    DESCRIPTION: str = ""

    def __init__(self) -> None:
        self._logger = logging.getLogger(f"guardian_app.engines.{self.ENGINE_NAME}")

    @abstractmethod
    async def inspect(self) -> Dict[str, Any]:
        ...

    @abstractmethod
    async def diagnose(self, telemetry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ...

    @abstractmethod
    async def propose_actions(self, diagnosis: Dict[str, Any]) -> List[Dict[str, Any]]:
        ...

    @abstractmethod
    async def execute(self, action: Dict[str, Any], approval_token: str) -> Dict[str, Any]:
        ...

    @abstractmethod
    async def verify(self, action_result: Dict[str, Any]) -> Dict[str, Any]:
        ...

    @abstractmethod
    async def report_health(self) -> Dict[str, Any]:
        ...

    def _authorize_execution(self, action: Any, approval_token: Optional[str]) -> tuple[str, Dict[str, Any]]:
        if not isinstance(action, dict):
            raise ValueError("action must be a dict containing 'action_type' and 'parameters'.")
        action_type = action.get("action_type")
        parameters = action.get("parameters") or {}
        if not action_type or not isinstance(action_type, str):
            raise ValueError("action dict missing valid 'action_type'.")

        from guardian_app.core.tokens import approval_token_authority
        approval_token_authority.verify_and_consume(
            approval_token,
            engine_name=self.ENGINE_NAME,
            action_type=action_type,
            parameters=parameters,
        )
        return action_type, parameters

    @staticmethod
    def _unpack_action_result(action_result: Any) -> tuple[str, Dict[str, Any]]:
        if not isinstance(action_result, dict):
            return "", {}
        action_type = action_result.get("action_type") or action_result.get("action") or ""
        parameters = action_result.get("parameters") or {}
        return str(action_type), parameters if isinstance(parameters, dict) else {}

    def _now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()
