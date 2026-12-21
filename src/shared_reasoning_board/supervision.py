from __future__ import annotations

import re
from pathlib import PurePath
from typing import Any

from .storage import BoardStore


SUPPORTED_EVENT_TYPES = {"agent_visible_thinking", "external_thought_summary", "public_plan", "public_decision"}
FILE_EXTENSIONS = (
    "py|js|jsx|ts|tsx|java|cs|go|rs|rb|php|cpp|c|h|hpp|kt|swift|sql|sh|ps1|cmd|bat|"
    "md|txt|json|jsonl|toml|yaml|yml|xml|html|css|scss|vue|svelte|ipynb|dockerfile"
)
PATH_RE = re.compile(
    rf"(?i)(?:[a-z]:[\\/][^\r\n`\"']+?\.(?:{FILE_EXTENSIONS})|"
    rf"(?:~?[\\/])?(?:[\w.@-]+[\\/])+[\w.@-]+\.(?:{FILE_EXTENSIONS})|"
    rf"\b[\w.@-]+\.(?:{FILE_EXTENSIONS})\b)(?=$|[\s`\"'\],);:])"
)
BACKTICK_RE = re.compile(r"`([^`\r\n]+)`")
CONTROL_RESOURCE_NAMES = {"agents.md", "claude.md", "gemini.md"}


def normalize_resource(value: str) -> str:
    text = value.strip().strip(".,:;()[]{}<>\"'").replace("\\", "/")
    while "//" in text:
        text = text.replace("//", "/")
    return text.casefold().rstrip("/")


def extract_resource_mentions(text: str) -> list[str]:
    candidates: list[str] = []
    for value in BACKTICK_RE.findall(text):
        if PATH_RE.fullmatch(value.strip()):
            candidates.append(value)
    candidates.extend(match.group(0) for match in PATH_RE.finditer(text))
    result = []
    seen = set()
    for candidate in candidates:
        normalized = normalize_resource(candidate)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(candidate.strip())
    return result


def resource_allowed(resource: str, allowed_resources: list[str]) -> bool:
    normalized = normalize_resource(resource)
    name = PurePath(normalized).name
    if name in CONTROL_RESOURCE_NAMES:
        return True
    for allowed in allowed_resources:
        allowed_normalized = normalize_resource(allowed)
        if not allowed_normalized:
            continue
        if normalized == allowed_normalized or normalized.endswith("/" + allowed_normalized):
            return True
        if name == PurePath(allowed_normalized).name:
            return True
    return False


def resource_denied(resource: str, denied_resources: list[str]) -> bool:
    normalized = normalize_resource(resource)
    for denied in denied_resources:
        denied_normalized = normalize_resource(denied)
        if denied_normalized and (
            normalized == denied_normalized
            or normalized.endswith("/" + denied_normalized)
            or normalized.startswith(denied_normalized + "/")
        ):
            return True
    return False


def matched_patterns(text: str, patterns: list[str]) -> list[str]:
    matches = []
    folded = text.casefold()
    for pattern in patterns:
        if pattern.startswith("re:"):
            try:
                if re.search(pattern[3:], text, re.IGNORECASE):
                    matches.append(pattern)
            except re.error:
                continue
        elif pattern.casefold() in folded:
            matches.append(pattern)
    return matches


class SupervisionEngine:
    def __init__(self, store: BoardStore):
        self.store = store

    def _matching_policies(self, task_id: str, agent_id: str, session_id: str) -> list[dict[str, Any]]:
        return [
            policy
            for policy in self.store.list_supervision_policies(task_id, active_only=True)
            if (not policy["target_agent"] or policy["target_agent"] == agent_id)
            and (not policy["session_id"] or policy["session_id"] == session_id)
        ]

    def analyze_event(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        task_id = str(event.get("task_id") or "")
        if not task_id or event.get("event_type") not in SUPPORTED_EVENT_TYPES:
            return []
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
        text = str(payload.get("text") or payload.get("summary") or "").strip()
        if not text:
            return []
        agent_id = str(event.get("agent_id") or "")
        session_id = str(payload.get("session_id") or payload.get("conversation_id") or "")
        resources = extract_resource_mentions(text)
        alerts = []
        for policy in self._matching_policies(task_id, agent_id, session_id):
            alerts.extend(
                self._evaluate(
                    policy=policy,
                    agent_id=agent_id,
                    session_id=session_id,
                    resources=resources,
                    text=text,
                    source_event_id=str(event["id"]),
                    source_kind="visible-thinking",
                )
            )
        return alerts

    def analyze_action(
        self,
        *,
        task_id: str,
        agent_id: str,
        session_id: str,
        resources: list[str],
        tool_name: str,
    ) -> list[dict[str, Any]]:
        alerts = []
        for policy in self._matching_policies(task_id, agent_id, session_id):
            alerts.extend(
                self._evaluate(
                    policy=policy,
                    agent_id=agent_id,
                    session_id=session_id,
                    resources=resources,
                    text=f"Tool {tool_name} requested resources: {', '.join(resources)}",
                    source_event_id=None,
                    source_kind="pre-action",
                )
            )
        return alerts

    def _evaluate(
        self,
        *,
        policy: dict[str, Any],
        agent_id: str,
        session_id: str,
        resources: list[str],
        text: str,
        source_event_id: str | None,
        source_kind: str,
    ) -> list[dict[str, Any]]:
        allowed = list(policy.get("allowed_resources") or [])
        denied = list(policy.get("denied_resources") or [])
        prohibited = list(policy.get("prohibited_patterns") or [])
        out_of_scope = [resource for resource in resources if allowed and not resource_allowed(resource, allowed)]
        explicitly_denied = [resource for resource in resources if resource_denied(resource, denied)]
        patterns = matched_patterns(text, prohibited)
        if not out_of_scope and not explicitly_denied and not patterns:
            return []
        reasons = []
        if out_of_scope:
            reasons.append("out-of-scope resources: " + ", ".join(out_of_scope[:6]))
        if explicitly_denied:
            reasons.append("denied resources: " + ", ".join(explicitly_denied[:6]))
        if patterns:
            reasons.append("prohibited patterns: " + ", ".join(patterns[:6]))
        reason = f"{policy['name']} detected " + "; ".join(reasons)
        evidence = {
            "source_kind": source_kind,
            "mentioned_resources": resources,
            "out_of_scope_resources": out_of_scope,
            "denied_resources": explicitly_denied,
            "matched_patterns": patterns,
            "allowed_resources": allowed,
            "text_excerpt": text[:1200],
        }
        signature = "|".join(sorted(normalize_resource(item) for item in out_of_scope + explicitly_denied))
        signature += "|" + "|".join(sorted(patterns))
        alert = self.store.create_supervision_alert(
            policy=policy,
            target_agent=agent_id,
            session_id=session_id,
            reason=reason,
            evidence=evidence,
            source_event_id=source_event_id,
            dedupe_key=f"supervision:v2:{policy['id']}:{source_event_id or source_kind}:{signature}",
        )
        reviewer = str(policy.get("reviewer_agent") or "")
        if reviewer:
            self.store.post_event(
                event_type="peer_review_requested",
                agent_id="supervisor",
                task_id=str(policy["task_id"]),
                summary=f"{reviewer} review requested for {agent_id}",
                payload={
                    "alert_id": alert["id"],
                    "reviewer_agent": reviewer,
                    "target_agent": agent_id,
                    "session_id": session_id,
                    "reason": reason,
                },
                source="supervision-engine",
                parent_event_id=alert["alert_event_id"],
                dedupe_key=f"peer-review:{alert['id']}:{reviewer}",
            )
        return [alert]

    def scan_task(self, task_id: str, *, limit: int = 1000) -> dict[str, Any]:
        events = self.store.list_events(task_id, limit)
        alerts = []
        analyzed = 0
        for event in events:
            if event.get("event_type") not in SUPPORTED_EVENT_TYPES:
                continue
            analyzed += 1
            alerts.extend(self.analyze_event(event))
        return {"task_id": task_id, "events_analyzed": analyzed, "alerts": alerts}
