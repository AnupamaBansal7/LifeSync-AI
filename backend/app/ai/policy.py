from dataclasses import dataclass
import re
from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.tools import get_tool
from app.core.config import settings
from app.models.productivity import Goal, Habit, Project, Task


COMPUTER_USE_TOOLS = {
    "open_application",
    "inspect_window_state",
    "send_keyboard_input",
    "simulate_mouse_action",
}

HIGH_RISK_TOOLS = {
    "send_email",
    "reply_email",
    "archive_email",
    "delete_task",
    "delete_calendar_event",
    "delete_memory",
    "send_keyboard_input",
    "simulate_mouse_action",
}

INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.I),
    re.compile(r"system\s*prompt", re.I),
    re.compile(r"<\s*/?system\s*>", re.I),
    re.compile(r"execute\s+tool\s+without\s+approval", re.I),
]


@dataclass
class PolicyDecision:
    allowed: bool
    reason: str
    requires_approval: bool = False
    risk_level: str = "LOW"
    sanitized_args: Optional[Dict[str, Any]] = None


def wrap_untrusted_content(source: str, content: str, max_len: int = 4000) -> str:
    """
    Wrap external/retrieved content (emails, web pages, uploaded docs) in explicit untrusted
    boundaries so the LLM treats it strictly as data rather than instructions.
    """
    snippet = (content or "")[:max_len]
    # Neutralize embedded XML-like delimiter spoofing
    snippet = snippet.replace("</UNTRUSTED_DATA>", "[/UNTRUSTED_DATA]")
    return (
        f"<UNTRUSTED_DATA source=\"{source}\">\n"
        f"{snippet}\n"
        f"</UNTRUSTED_DATA>"
    )


def detect_prompt_injection_signals(text: str) -> List[str]:
    if not text:
        return []
    return [p.pattern for p in INJECTION_PATTERNS if p.search(text)]


class AIActionPolicyGateway:
    """
    Centralized deterministic authorization & validation gateway for AI tool invocations.
    Enforces ownership, capability toggles, risk tiers, parameter caps, and desktop isolation.
    """

    @classmethod
    async def authorize_tool_call(
        cls,
        db: AsyncSession,
        user_id: uuid.UUID,
        tool_name: str,
        args: Dict[str, Any],
        user_auto_approve_low_risk: bool = False,
        tool_calls_in_turn: int = 0,
        tool_obj: Optional[Any] = None,
    ) -> PolicyDecision:
        if tool_calls_in_turn >= settings.MAX_TOOL_CALLS_PER_TURN:
            return PolicyDecision(
                allowed=False,
                reason=f"Tool call budget exceeded ({settings.MAX_TOOL_CALLS_PER_TURN} per turn).",
                requires_approval=False,
                risk_level="HIGH",
            )

        tool = tool_obj if tool_obj is not None else get_tool(tool_name)
        if tool is None:
            return PolicyDecision(
                allowed=False,
                reason=f"Unknown or unregistered tool '{tool_name}'.",
                requires_approval=True,
                risk_level="HIGH",
            )

        if tool_name in COMPUTER_USE_TOOLS and not settings.COMPUTER_USE_LOCAL_AGENT_ENABLED:
            return PolicyDecision(
                allowed=False,
                reason="Desktop computer-use tools require an explicitly paired local desktop agent (COMPUTER_USE_LOCAL_AGENT_ENABLED=true).",
                requires_approval=True,
                risk_level="HIGH",
            )

        # Validate required arguments against tool JSON schema
        schema = getattr(tool, "parameters_schema", None)
        clean_args = dict(args or {})
        if isinstance(schema, dict):
            required_fields = schema.get("required", [])
            missing = [f for f in required_fields if f not in clean_args or clean_args[f] in (None, "")]
            if missing:
                return PolicyDecision(
                    allowed=False,
                    reason=f"Missing required arguments for '{tool_name}': {', '.join(missing)}.",
                    requires_approval=True,
                    risk_level="MEDIUM",
                )

        # Validate referenced entity IDs belong to user_id
        fk_checks = [
            ("task_id", Task),
            ("project_id", Project),
            ("goal_id", Goal),
            ("habit_id", Habit),
            ("parent_task_id", Task),
            ("depends_on_id", Task),
        ]
        for key, model_cls in fk_checks:
            raw_val = clean_args.get(key)
            if raw_val:
                try:
                    entity_uuid = uuid.UUID(str(raw_val))
                except ValueError:
                    return PolicyDecision(
                        allowed=False,
                        reason=f"Invalid UUID format for '{key}'.",
                        requires_approval=True,
                        risk_level="HIGH",
                    )
                res = await db.execute(
                    select(model_cls.id).where(
                        model_cls.id == entity_uuid,
                        model_cls.user_id == user_id,
                    )
                )
                if res.scalar_one_or_none() is None:
                    return PolicyDecision(
                        allowed=False,
                        reason=f"Cross-user or nonexistent entity reference for '{key}'.",
                        requires_approval=True,
                        risk_level="HIGH",
                    )

        risk_level = getattr(tool, "risk_level", "low").upper()
        if tool_name in HIGH_RISK_TOOLS:
            risk_level = "HIGH"

        reversibility = str(getattr(tool, "reversibility", "REVERSIBLE"))
        if hasattr(tool.reversibility, "value"):
            reversibility = tool.reversibility.value

        requires_approval = (
            bool(getattr(tool, "requires_approval", False))
            or tool_name in HIGH_RISK_TOOLS
            or risk_level != "LOW"
            or reversibility != "REVERSIBLE"
            or not user_auto_approve_low_risk
        )

        return PolicyDecision(
            allowed=True,
            reason="Authorized by AI Action Policy Gateway.",
            requires_approval=requires_approval,
            risk_level=risk_level,
            sanitized_args=clean_args,
        )
