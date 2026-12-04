"""Parse structured worker results. Broken JSON is never success."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Literal

from ai_company.services.redact import redact_text, single_line


@dataclass(frozen=True)
class ParsedResult:
    ok: bool
    result: dict[str, Any] | None
    error: str | None = None


_REQUIRED = ("status",)
_REVIEW_VERDICTS = frozenset({"PASS", "FAIL", "UNCERTAIN"})
_JUDGE_VERDICTS = frozenset({"PASS", "REJECT", "HUMAN_ESCALATION"})
_FINDING_SEVERITIES = frozenset({"critical", "high", "medium", "low", "info"})


def _extract_json_object(text: str) -> dict[str, Any] | None:
    """Parse a JSON object from raw text or from the last {...} embedded in prose."""
    text = text.strip()
    if not text:
        return None
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    matches = list(re.finditer(r"\{[\s\S]*\}", text))
    for match in reversed(matches):
        try:
            data = json.loads(match.group(0))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            continue
    return None


def _coerce_dict(data: Any) -> dict[str, Any] | None:
    if isinstance(data, dict):
        return data
    if isinstance(data, str):
        return _extract_json_object(data)
    return None


def _unwrap_agent_envelope(data: dict[str, Any]) -> dict[str, Any]:
    """
    Cursor `agent --output-format json` may wrap the worker payload:

      {"type":"result","subtype":"success","result":"<json-string-or-object>", ...}

    Real agents often put prose + JSON inside `result` (a string). Prefer the
    innermost worker payload when present.
    """
    if data.get("type") == "result" and "result" in data:
        inner = _coerce_dict(data["result"])
        if inner is not None:
            return inner
        # Nested string that itself is an envelope
        if isinstance(data["result"], str):
            nested = _extract_json_object(data["result"])
            if nested is not None:
                return _unwrap_agent_envelope(nested) if nested.get("type") == "result" else nested
    if "status" in data or "verdict" in data:
        return data
    return data


def _try_load(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if not text:
        return None
    data = _extract_json_object(text)
    if data is None:
        return None
    return _unwrap_agent_envelope(data)


def _normalize_finding(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    severity = str(raw.get("severity") or "medium").lower()
    if severity not in _FINDING_SEVERITIES:
        severity = "medium"
    evidence = raw.get("evidence") or []
    if isinstance(evidence, str):
        evidence = [evidence]
    if not isinstance(evidence, list):
        evidence = []
    return {
        "severity": severity,
        "category": str(raw.get("category") or "general"),
        "description": str(raw.get("description") or raw.get("message") or ""),
        "evidence": [str(e) for e in evidence],
        "recommended_fix": str(raw.get("recommended_fix") or ""),
    }


def parse_structured_result(stdout: str) -> ParsedResult:
    data = _try_load(stdout)
    if data is None:
        return ParsedResult(ok=False, result=None, error="unparseable_or_missing_json")

    for key in _REQUIRED:
        if key not in data:
            return ParsedResult(ok=False, result=data, error=f"missing_field:{key}")

    status = str(data.get("status", "")).lower()
    if status in {"done", "success", "ok", "complete"}:
        status = "completed"
    if status not in {"completed", "failed"}:
        return ParsedResult(ok=False, result=data, error=f"invalid_status:{_err_val(status)}")

    # Normalize optional fields
    normalized = {
        "status": status,
        "changed_files": data.get("changed_files") or [],
        "tests": data.get("tests") or {"passed": 0, "failed": 0},
        "commit": data.get("commit"),
        "issues": normalize_issues(data.get("issues") or data.get("unresolved_issues")),
        # Keep the worker's own summary (department_work stores it as the deliverable trace).
        "summary": str(data.get("summary") or ""),
    }
    # department_work: the full Markdown deliverable (written to docs/<部>/ by the secretary).
    document = data.get("document")
    if isinstance(document, str) and document.strip():
        normalized["document"] = document[:_MAX_DOCUMENT_CHARS]
    if status != "completed":
        return ParsedResult(ok=False, result=normalized, error="status_not_completed")
    return ParsedResult(ok=True, result=normalized, error=None)


_MAX_DOCUMENT_CHARS = 50_000

_CAUSE_RE = re.compile(r"[^A-Za-z0-9_:./=-]+")


def failure_cause_of(
    result_json: Any, *, exit_code: int | None = None, timed_out: bool = False
) -> str:
    """Short machine cause of a failed run (parse / evidence / timeout / exit code).

    Built only from orchestrator-generated keys and sanitised to a safe charset,
    so it can go into escalation reasons and the 社長向け stuck explanation.
    """
    if timed_out:
        return "timeout"
    data = result_json if isinstance(result_json, dict) else {}
    if exit_code not in (None, 0) and data.get("parse_error") == "unparseable_or_missing_json":
        # The CLI crashed before printing anything: its exit code is the cause.
        return f"exit_code={int(exit_code)}"
    for key in ("evidence_error", "parse_error"):
        value = data.get(key)
        if value:
            return _CAUSE_RE.sub("_", str(value))[:80]
    if data.get("timed_out"):
        return "timeout"
    if exit_code not in (None, 0):
        return f"exit_code={int(exit_code)}"
    return ""


def normalize_issues(value: Any, *, max_items: int = 50) -> list[str]:
    """Coerce untrusted worker ``issues`` into a list of strings.

    list/tuple -> each item as str; a single str -> ``[value]``; anything else
    (int, dict, None, ...) -> ``[]``. Never raises.
    """
    if isinstance(value, str):
        items: list[Any] = [value] if value.strip() else []
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        items = []
    return [str(i) for i in items[:max_items]]


def parse_reviewer_result(stdout: str) -> ParsedResult:
    """
    Reviewer structured output (No-look).

    Accepts either:
      {"verdict":"PASS|FAIL|UNCERTAIN", ...}
    or coding-style status with optional verdict:
      {"status":"completed","verdict":"PASS", ...}
    """
    data = _try_load(stdout)
    if data is None:
        return ParsedResult(ok=False, result=None, error="unparseable_or_missing_json")

    verdict_raw = data.get("verdict")
    status = str(data.get("status", "")).lower() if data.get("status") is not None else ""

    if verdict_raw is None:
        if status == "completed":
            verdict_raw = "PASS"
        elif status == "failed":
            verdict_raw = "FAIL"
        else:
            return ParsedResult(ok=False, result=data, error="missing_field:verdict")

    verdict = str(verdict_raw).upper()
    if verdict in {"COMPLETED", "SUCCESS", "OK"}:
        verdict = "PASS"
    if verdict not in _REVIEW_VERDICTS:
        return ParsedResult(ok=False, result=data, error=f"invalid_verdict:{_err_val(verdict)}")

    # Explicit failed status without FAIL/UNCERTAIN is not a successful review run
    if status == "failed" and verdict == "PASS":
        return ParsedResult(ok=False, result=data, error="status_failed_with_pass_verdict")

    findings_raw = data.get("findings") or []
    findings: list[dict[str, Any]] = []
    if isinstance(findings_raw, list):
        for item in findings_raw:
            normalized_finding = _normalize_finding(item)
            if normalized_finding is not None:
                findings.append(normalized_finding)

    evidence = data.get("evidence") or []
    if isinstance(evidence, str):
        evidence = [evidence]
    if not isinstance(evidence, list):
        evidence = []

    try:
        confidence = float(data.get("confidence", 0.8))
    except (TypeError, ValueError):
        confidence = 0.8
    confidence = max(0.0, min(1.0, confidence))

    normalized = {
        "status": "completed",
        "verdict": verdict,
        "summary": str(data.get("summary") or ""),
        "findings": findings,
        "evidence": evidence,
        "confidence": confidence,
    }
    # FAIL/UNCERTAIN are still successful *executions* (worker completed review)
    return ParsedResult(ok=True, result=normalized, error=None)


def parse_judge_result(stdout: str) -> ParsedResult:
    """Judge structured output. Hard rules remain authoritative; this captures AI proposal."""
    data = _try_load(stdout)
    if data is None:
        return ParsedResult(ok=False, result=None, error="unparseable_or_missing_json")

    verdict_raw = data.get("verdict")
    status = str(data.get("status", "")).lower() if data.get("status") is not None else ""
    if verdict_raw is None:
        if status == "completed":
            verdict_raw = "PASS"
        elif status == "failed":
            verdict_raw = "REJECT"
        else:
            return ParsedResult(ok=False, result=data, error="missing_field:verdict")

    verdict = str(verdict_raw).upper()
    if verdict in {"FAIL", "FAILED"}:
        verdict = "REJECT"
    if verdict not in _JUDGE_VERDICTS:
        return ParsedResult(ok=False, result=data, error=f"invalid_verdict:{_err_val(verdict)}")

    def _list_field(name: str) -> list[Any]:
        value = data.get(name) or []
        return value if isinstance(value, list) else []

    normalized = {
        "status": "completed",
        "verdict": verdict,
        "reason": str(data.get("reason") or data.get("summary") or ""),
        "blocking_findings": _list_field("blocking_findings"),
        "non_blocking_findings": _list_field("non_blocking_findings"),
        "conflicts": _list_field("conflicts"),
        "repair_tasks": _list_field("repair_tasks"),
    }
    return ParsedResult(ok=True, result=normalized, error=None)


def parse_supervisor_result(stdout: str) -> ParsedResult:
    """Parse a supervisor's bounded decision instead of treating it as coding output."""
    data = _try_load(stdout)
    if data is None:
        return ParsedResult(ok=False, result=None, error="unparseable_or_missing_json")
    status = str(data.get("status") or "completed").lower()
    if status in {"done", "success", "ok", "complete"}:
        status = "completed"
    if status != "completed":
        return ParsedResult(ok=False, result=data, error=f"invalid_status:{_err_val(status)}")
    decision = str(data.get("decision") or "RETRY").upper()
    if decision not in {"RETRY", "REASSIGN", "ESCALATE"}:
        return ParsedResult(ok=False, result=data, error=f"invalid_decision:{_err_val(decision)}")
    try:
        confidence = float(data.get("confidence", 0.7))
    except (TypeError, ValueError):
        confidence = 0.7
    normalized = {
        "status": "completed",
        "decision": decision,
        "reason": str(data.get("reason") or data.get("summary") or ""),
        "instructions": str(
            data.get("instructions") or data.get("guidance") or data.get("summary") or ""
        ),
        "target_role": str(data.get("target_role") or ""),
        "confidence": max(0.0, min(1.0, confidence)),
    }
    return ParsedResult(ok=True, result=normalized, error=None)


# --- HeadBrief (部長所見) ----------------------------------------------------

HEAD_BRIEF_LIMITS = {
    "statement": 400,
    "list_items": 5,
    "list_item_len": 200,
    "open_questions": 3,
    "handoff_requests": 3,
    "work_orders": 2,
    "title": 80,
    "long_text": 600,
    "depends_on_titles": 3,
}
def _known_department_ids() -> set[str]:
    from ai_company.org import DEPARTMENTS

    return {d.id for d in DEPARTMENTS}


def _err_val(value: object, limit: int = 40) -> str:
    """LLM value echoed in an error string: redacted, one line, short.

    Errors flow into ``fallback_reason`` / audit metadata / audit.jsonl (L-1).
    """
    # Truncate first: redaction cost grows with the input, and the value is
    # attacker-sized LLM output (M-1).
    return single_line(redact_text(str(value)[: limit * 5]))[:limit]


_HEAD_BRIEF_STATUSES = frozenset({"completed", "declined"})
_HEAD_DECIDERS = frozenset({"president", "specialist"})
_WORK_ORDER_REQUIRED = (
    "key",
    "section_id",
    "role_required",
    "title",
    "objective",
    "acceptance_criteria",
)
_WORK_ORDER_KEY_RE = re.compile(r"^[a-z_]+\.[a-z_]+$")


def _str_list(value: Any, *, max_items: int, max_len: int) -> list[str] | None:
    if value is None:
        return []
    if not isinstance(value, list):
        return None
    return [str(v)[:max_len] for v in value if isinstance(v, (str, int, float))][:max_items]


def parse_head_brief_result(stdout: str) -> ParsedResult:
    """Parse a department head's brief (HeadBrief JSON). Fail closed on shape errors.

    Structure/type errors make the whole brief unparseable (→ template fallback).
    Lengths and list sizes are clamped, never trusted. Semantic checks (own
    department / section / role, known dependencies, caps) are the secretary's
    job in ``head_briefs.validate_head_brief``.
    """
    lim = HEAD_BRIEF_LIMITS
    data = _try_load(stdout)
    if data is None:
        return ParsedResult(ok=False, result=None, error="unparseable_or_missing_json")
    for key in ("status", "department_id", "statement", "work_orders", "confidence"):
        if key not in data:
            return ParsedResult(ok=False, result=data, error=f"missing_field:{key}")
    status = str(data.get("status") or "").lower()
    if status not in _HEAD_BRIEF_STATUSES:
        return ParsedResult(ok=False, result=data, error=f"invalid_status:{_err_val(status)}")
    if not isinstance(data.get("department_id"), str) or not data["department_id"].strip():
        return ParsedResult(ok=False, result=data, error="invalid_department_id")
    if not isinstance(data.get("statement"), str):
        return ParsedResult(ok=False, result=data, error="invalid_statement")
    conf_raw = data.get("confidence")
    if isinstance(conf_raw, bool) or not isinstance(conf_raw, (int, float)):
        return ParsedResult(ok=False, result=data, error="invalid_confidence")
    if not 0.0 <= float(conf_raw) <= 1.0:
        return ParsedResult(ok=False, result=data, error="confidence_out_of_range")

    commitments = _str_list(
        data.get("commitments"), max_items=lim["list_items"], max_len=lim["list_item_len"]
    )
    concerns = _str_list(
        data.get("concerns"), max_items=lim["list_items"], max_len=lim["list_item_len"]
    )
    if commitments is None or concerns is None:
        return ParsedResult(ok=False, result=data, error="invalid_string_list")

    notes: list[str] = []
    questions: list[dict[str, str]] = []
    raw_q = data.get("open_questions") or []
    if not isinstance(raw_q, list):
        return ParsedResult(ok=False, result=data, error="invalid_open_questions")
    for q in raw_q:
        if not isinstance(q, dict) or not isinstance(q.get("question"), str):
            return ParsedResult(ok=False, result=data, error="invalid_open_question")
        decider = str(q.get("decider") or "")
        if decider not in _HEAD_DECIDERS:
            return ParsedResult(ok=False, result=data, error=f"invalid_decider:{_err_val(decider)}")
        questions.append(
            {"question": q["question"][: lim["list_item_len"]], "decider": decider}
        )
    if len(questions) > lim["open_questions"]:
        notes.append("open_questions_truncated")
        questions = questions[: lim["open_questions"]]

    handoffs: list[dict[str, str]] = []
    raw_h = data.get("handoff_requests") or []
    if not isinstance(raw_h, list):
        return ParsedResult(ok=False, result=data, error="invalid_handoff_requests")
    for h in raw_h:
        if (
            not isinstance(h, dict)
            or not isinstance(h.get("to_department_id"), str)
            or not isinstance(h.get("request"), str)
        ):
            return ParsedResult(ok=False, result=data, error="invalid_handoff_request")
        if h["to_department_id"].strip() not in _known_department_ids():
            # Free text from the LLM: only known 部 ids may appear in minutes / constraints.
            notes.append("handoff_unknown_department_dropped")
            continue
        handoffs.append(
            {
                "to_department_id": h["to_department_id"].strip(),
                "request": h["request"][: lim["list_item_len"]],
            }
        )
    if len(handoffs) > lim["handoff_requests"]:
        notes.append("handoff_requests_truncated")
        handoffs = handoffs[: lim["handoff_requests"]]

    raw_orders = data.get("work_orders")
    if not isinstance(raw_orders, list):
        return ParsedResult(ok=False, result=data, error="invalid_work_orders")
    orders: list[dict[str, Any]] = []
    for raw in raw_orders:
        if not isinstance(raw, dict):
            return ParsedResult(ok=False, result=data, error="invalid_work_order")
        for key in _WORK_ORDER_REQUIRED:
            if not isinstance(raw.get(key), str) or not raw[key].strip():
                return ParsedResult(
                    ok=False, result=data, error=f"work_order_missing_field:{key}"
                )
        if not _WORK_ORDER_KEY_RE.match(raw["key"]):
            return ParsedResult(
                ok=False, result=data, error=f"invalid_work_order_key:{_err_val(raw['key'])}"
            )
        priority = raw.get("priority", 50)
        if isinstance(priority, bool) or not isinstance(priority, int):
            return ParsedResult(ok=False, result=data, error="invalid_work_order_priority")
        deps = _str_list(
            raw.get("depends_on_titles"),
            max_items=lim["depends_on_titles"],
            max_len=lim["title"] * 4,
        )
        if deps is None:
            return ParsedResult(ok=False, result=data, error="invalid_depends_on_titles")
        orders.append(
            {
                "key": raw["key"],
                "section_id": raw["section_id"],
                "role_required": raw["role_required"],
                # one line: a newline here would escape the quoted DATA block
                # of later prompts (agent-b T2S4 H-1)
                "title": single_line(raw["title"])[: lim["title"]],
                "objective": single_line(raw["objective"])[: lim["long_text"]],
                "acceptance_criteria": single_line(raw["acceptance_criteria"])[
                    : lim["long_text"]
                ],
                "priority": max(30, min(80, priority)),
                "depends_on_titles": [single_line(d) for d in deps],
            }
        )
    if len(orders) > lim["work_orders"]:
        notes.append("work_orders_truncated")
        orders = orders[: lim["work_orders"]]

    normalized = {
        "status": status,
        "department_id": data["department_id"].strip(),
        "statement": data["statement"][: lim["statement"]],
        "commitments": commitments,
        "concerns": concerns,
        "open_questions": questions,
        "handoff_requests": handoffs,
        "work_orders": orders,
        "confidence": float(conf_raw),
        "parse_notes": notes,
    }
    return ParsedResult(ok=True, result=normalized, error=None)


# --- AttendanceReview (招集見直し) --------------------------------------------

ATTENDANCE_REVIEW_LIMITS = {"summon": 4, "reason": 200, "summary": 400}


def parse_attendance_review_result(stdout: str) -> ParsedResult:
    """Parse the secretariat's attendance review. Fail closed on shape errors.

    Unknown department ids are dropped (never echoed into minutes). Whether a
    department may be added at all (absent at the meeting, cap) is checked by
    ``attendance_review.apply_attendance_review``.
    """
    lim = ATTENDANCE_REVIEW_LIMITS
    data = _try_load(stdout)
    if data is None:
        return ParsedResult(ok=False, result=None, error="unparseable_or_missing_json")
    for key in ("status", "summon", "confidence"):
        if key not in data:
            return ParsedResult(ok=False, result=data, error=f"missing_field:{key}")
    status = str(data.get("status") or "").lower()
    if status != "completed":
        return ParsedResult(ok=False, result=data, error=f"invalid_status:{_err_val(status)}")
    conf_raw = data.get("confidence")
    if isinstance(conf_raw, bool) or not isinstance(conf_raw, (int, float)):
        return ParsedResult(ok=False, result=data, error="invalid_confidence")
    if not 0.0 <= float(conf_raw) <= 1.0:
        return ParsedResult(ok=False, result=data, error="confidence_out_of_range")
    raw = data.get("summon")
    if not isinstance(raw, list):
        return ParsedResult(ok=False, result=data, error="invalid_summon")
    known = _known_department_ids()
    notes: list[str] = []
    summon: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("department_id"), str)
            or not isinstance(item.get("reason"), str)
        ):
            return ParsedResult(ok=False, result=data, error="invalid_summon_item")
        dept_id = item["department_id"].strip()
        if dept_id not in known:
            notes.append("summon_unknown_department_dropped")
            continue
        if dept_id in seen:
            continue
        seen.add(dept_id)
        summon.append({"department_id": dept_id, "reason": item["reason"][: lim["reason"]]})
    if len(summon) > lim["summon"]:
        notes.append("summon_truncated")
        summon = summon[: lim["summon"]]
    normalized: dict[str, Any] = {
        "status": status,
        "summon": summon,
        "summary": str(data.get("summary") or "")[: lim["summary"]],
        "confidence": float(conf_raw),
        "notes": notes,
    }
    return ParsedResult(ok=True, result=normalized, error=None)


# --- OrgPlan (組織設計) -------------------------------------------------------

ORG_PLAN_LIMITS = {
    "summary": 600,
    "name": 60,
    "text": 400,
    "instructions": 1500,
    "objective": 1500,
    "acceptance": 600,
    "title": 80,
    "departments": 8,
    "sections": 6,
    "roles": 6,
    "workflow": 30,
    "permissions": 12,
    "deliverables": 5,
    "depends_on": 8,
    "open_questions": 3,
    "closure_checks": 12,
    "qa_sections": 2,
}
_ORG_STATUSES = frozenset({"completed", "template"})
ORG_DELIVERABLE_TYPES = frozenset({"software", "document", "research", "mixed", "other"})


def _org_str(value: Any, limit: int) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()[:limit]


def _org_role(raw: Any) -> dict[str, Any] | None:
    lim = ORG_PLAN_LIMITS
    if not isinstance(raw, dict):
        return None
    rid = _org_str(raw.get("id"), 64)
    title = _org_str(raw.get("title_ja"), lim["name"])
    if rid is None or title is None:
        return None
    perms = raw.get("permissions")
    if not isinstance(perms, list) or not all(isinstance(p, str) for p in perms):
        return None
    return {
        "id": rid,
        "title_ja": title,
        "handles": str(raw.get("handles") or "")[: lim["text"]],
        "instructions": str(raw.get("instructions") or "")[: lim["instructions"]],
        "permissions": [p.strip() for p in perms][: lim["permissions"]],
    }


def parse_org_design_result(stdout: str) -> ParsedResult:
    """Parse the org-design worker's OrgPlan JSON. Fail closed on shape errors.

    Structure/type errors make the plan unparseable (→ fixed template). Lengths
    and list sizes are clamped. Ids, permissions, the reporting line, the
    workflow graph and the caps are checked by ``org_design.validate_org_plan``.
    ``status: "template"`` means "use the fixed template" (the mock answers so).
    """
    lim = ORG_PLAN_LIMITS
    data = _try_load(stdout)
    if data is None:
        return ParsedResult(ok=False, result=None, error="unparseable_or_missing_json")
    status = str(data.get("status") or "").lower()
    if status not in _ORG_STATUSES:
        return ParsedResult(ok=False, result=data, error=f"invalid_status:{_err_val(status)}")
    conf_raw = data.get("confidence", 0.5)
    if isinstance(conf_raw, bool) or not isinstance(conf_raw, (int, float)):
        return ParsedResult(ok=False, result=data, error="invalid_confidence")
    if status == "template":
        return ParsedResult(
            ok=True,
            result={
                "status": "template",
                "summary": str(data.get("summary") or "")[: lim["summary"]],
                "confidence": float(conf_raw),
            },
        )
    dtype = str(data.get("deliverable_type") or "").lower()
    if dtype not in ORG_DELIVERABLE_TYPES:
        return ParsedResult(
            ok=False, result=data, error=f"invalid_deliverable_type:{_err_val(dtype)}"
        )
    notes: list[str] = []
    raw_depts = data.get("departments")
    if not isinstance(raw_depts, list) or not raw_depts:
        return ParsedResult(ok=False, result=data, error="invalid_departments")
    if len(raw_depts) > lim["departments"]:
        notes.append("departments_truncated")
    departments: list[dict[str, Any]] = []
    for raw in raw_depts[: lim["departments"]]:
        if not isinstance(raw, dict):
            return ParsedResult(ok=False, result=data, error="invalid_department")
        did = _org_str(raw.get("id"), 64)
        name = _org_str(raw.get("name_ja"), lim["name"])
        head = raw.get("head")
        if did is None or name is None or not isinstance(head, dict):
            return ParsedResult(ok=False, result=data, error="invalid_department")
        head_id = _org_str(head.get("id"), 64)
        head_title = _org_str(head.get("title_ja"), lim["name"])
        if head_id is None or head_title is None:
            return ParsedResult(ok=False, result=data, error="invalid_department_head")
        raw_sections = raw.get("sections")
        if not isinstance(raw_sections, list):
            return ParsedResult(ok=False, result=data, error="invalid_sections")
        sections: list[dict[str, Any]] = []
        for rs in raw_sections[: lim["sections"]]:
            if not isinstance(rs, dict):
                return ParsedResult(ok=False, result=data, error="invalid_section")
            sid = _org_str(rs.get("id"), 64)
            sname = _org_str(rs.get("name_ja"), lim["name"])
            raw_roles = rs.get("roles")
            if sid is None or sname is None or not isinstance(raw_roles, list):
                return ParsedResult(ok=False, result=data, error="invalid_section")
            roles = []
            for rr in raw_roles[: lim["roles"]]:
                role = _org_role(rr)
                if role is None:
                    return ParsedResult(ok=False, result=data, error="invalid_role")
                roles.append(role)
            sections.append(
                {
                    "id": sid,
                    "name_ja": sname,
                    "handles": str(rs.get("handles") or "")[: lim["text"]],
                    "roles": roles,
                }
            )
        departments.append(
            {
                "id": did,
                "name_ja": name,
                "mission": str(raw.get("mission") or "")[: lim["text"]],
                "head": {"id": head_id, "title_ja": head_title},
                "sections": sections,
            }
        )
    raw_flow = data.get("workflow")
    if not isinstance(raw_flow, list) or not raw_flow:
        return ParsedResult(ok=False, result=data, error="invalid_workflow")
    if len(raw_flow) > lim["workflow"]:
        notes.append("workflow_truncated")
    workflow: list[dict[str, Any]] = []
    for raw in raw_flow[: lim["workflow"]]:
        if not isinstance(raw, dict):
            return ParsedResult(ok=False, result=data, error="invalid_workflow_item")
        key = _org_str(raw.get("key"), 64)
        title = _org_str(raw.get("title"), lim["title"])
        role_ref = _org_str(raw.get("role"), 64)
        objective = _org_str(raw.get("objective"), lim["objective"])
        acceptance = _org_str(raw.get("acceptance_criteria"), lim["acceptance"])
        if None in (key, title, role_ref, objective, acceptance):
            return ParsedResult(ok=False, result=data, error="invalid_workflow_item")
        deps = _str_list(raw.get("depends_on"), max_items=lim["depends_on"], max_len=64)
        files = _str_list(raw.get("deliverables"), max_items=lim["deliverables"], max_len=200)
        if deps is None or files is None:
            return ParsedResult(ok=False, result=data, error="invalid_workflow_item")
        workflow.append(
            {
                "key": key,
                "title": title,
                "role": role_ref,
                "objective": objective,
                "acceptance_criteria": acceptance,
                "depends_on": deps,
                "deliverables": files,
                "risk_level": str(raw.get("risk_level") or "medium").lower()[:16],
            }
        )
    questions: list[dict[str, str]] = []
    raw_q = data.get("open_questions") or []
    if not isinstance(raw_q, list):
        return ParsedResult(ok=False, result=data, error="invalid_open_questions")
    for q in raw_q[: lim["open_questions"]]:
        if isinstance(q, dict) and isinstance(q.get("question"), str) and q["question"].strip():
            decider = "president" if q.get("decider") == "president" else "specialist"
            questions.append({"question": q["question"][:200], "decider": decider})
    # 完了前の点検（自問ループ）の観点。不正な形は「指定なし」扱い（不採用にはしない）
    checks = _str_list(data.get("closure_checks"), max_items=lim["closure_checks"], max_len=32)
    if checks is None:
        notes.append("closure_checks_ignored")
    # 品質保証部に足す課（形が不正なら足さない。不採用にはしない）
    qa_sections: list[dict[str, str]] = []
    raw_qa = data.get("qa_sections") or []
    if not isinstance(raw_qa, list):
        notes.append("qa_sections_ignored")
        raw_qa = []
    for rq in raw_qa[: lim["qa_sections"]]:
        if not isinstance(rq, dict):
            notes.append("qa_sections_ignored")
            continue
        qid = _org_str(rq.get("id"), 64)
        qname = _org_str(rq.get("name_ja"), lim["name"])
        if qid is None or qname is None:
            notes.append("qa_sections_ignored")
            continue
        qa_sections.append(
            {
                "id": qid,
                "name_ja": qname,
                "handles": str(rq.get("handles") or "")[: lim["text"]],
                "focus": str(rq.get("focus") or "")[: lim["instructions"]],
            }
        )
    return ParsedResult(
        ok=True,
        result={
            "status": "completed",
            "deliverable_type": dtype,
            "closure_checks": checks,
            "qa_sections": qa_sections,
            "summary": str(data.get("summary") or "")[: lim["summary"]],
            "departments": departments,
            "workflow": workflow,
            "open_questions": questions,
            "confidence": max(0.0, min(1.0, float(conf_raw))),
            "notes": notes,
        },
    )


RoleParseKind = Literal[
    "coding", "reviewer", "judge", "supervisor", "head", "attendance", "closure", "org"
]

_CLOSURE_VERDICTS = frozenset({"CLEAR", "GAPS"})
_MAX_CLOSURE_PROPOSALS = 20
_MAX_PROPOSAL_FIELD_CHARS = 4_000


def parse_closure_result(stdout: str) -> ParsedResult:
    """Closure audits (本当にもう無いか？ etc.) answer with ``closure_verdict``.

    The role prompts ask for ``{"closure_verdict", "summary", "proposed_tasks"}``
    and no ``status``; requiring the coding ``status`` field failed every real
    audit (live Cursor, 2026-11-18). ``status`` is optional here, but an explicit
    ``failed`` is still a failure, and a missing/unknown verdict is never success.
    The verdict and proposals are kept: dropping them turned GAPS into CLEAR.
    """
    data = _try_load(stdout)
    if data is None:
        return ParsedResult(ok=False, result=None, error="unparseable_or_missing_json")

    status = str(data.get("status", "completed") or "completed").lower()
    if status in {"done", "success", "ok", "complete"}:
        status = "completed"
    if status not in {"completed", "failed"}:
        return ParsedResult(ok=False, result=data, error=f"invalid_status:{_err_val(status)}")

    raw_verdict = data.get("closure_verdict", data.get("verdict"))
    verdict = str(raw_verdict or "").strip().upper()
    raw_proposals = data.get("proposed_tasks")
    proposals: list[dict[str, Any]] = []
    if isinstance(raw_proposals, list):
        for item in raw_proposals[:_MAX_CLOSURE_PROPOSALS]:
            if isinstance(item, dict):
                proposals.append(
                    {
                        str(k)[:64]: (
                            v[:_MAX_PROPOSAL_FIELD_CHARS] if isinstance(v, str) else v
                        )
                        for k, v in item.items()
                        if isinstance(v, (str, int, float, bool)) or v is None
                    }
                )
    if verdict not in _CLOSURE_VERDICTS:
        return ParsedResult(
            ok=False, result=data, error=f"invalid_closure_verdict:{_err_val(verdict)}"
        )

    normalized: dict[str, Any] = {
        "status": status,
        "closure_verdict": verdict,
        "summary": str(data.get("summary") or ""),
        "proposed_tasks": proposals,
        "changed_files": data.get("changed_files") or [],
        "issues": normalize_issues(data.get("issues") or data.get("unresolved_issues")),
    }
    if status != "completed":
        return ParsedResult(ok=False, result=normalized, error="status_not_completed")
    return ParsedResult(ok=True, result=normalized, error=None)


def parse_for_kind(stdout: str, kind: RoleParseKind) -> ParsedResult:
    if kind == "org":
        return parse_org_design_result(stdout)
    if kind == "head":
        return parse_head_brief_result(stdout)
    if kind == "attendance":
        return parse_attendance_review_result(stdout)
    if kind == "supervisor":
        return parse_supervisor_result(stdout)
    if kind == "reviewer":
        return parse_reviewer_result(stdout)
    if kind == "judge":
        return parse_judge_result(stdout)
    if kind == "closure":
        return parse_closure_result(stdout)
    return parse_structured_result(stdout)
