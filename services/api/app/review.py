"""Structured observations for the coach. A future replay parser can supply the same schema."""

from typing import Literal

from langchain_core.tools import tool
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid")
    frame: int = Field(ge=0, strict=True)
    rule_id: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    decision: Literal["good", "mistake", "unknown"]
    outcome: Literal["success", "failure", "unknown"]


class ReviewRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [
                {
                    "question": "这组合成对局里，我最该练什么？给出证据和训练目标。",
                    "events": [
                        {
                            "frame": 120,
                            "rule_id": "anti_air",
                            "decision": "mistake",
                            "outcome": "failure",
                        },
                        {
                            "frame": 460,
                            "rule_id": "anti_air",
                            "decision": "mistake",
                            "outcome": "success",
                        },
                        {
                            "frame": 830,
                            "rule_id": "throw_tech",
                            "decision": "good",
                            "outcome": "failure",
                        },
                    ],
                }
            ]
        },
    )
    question: str = Field(min_length=1, max_length=1000)
    events: list[Event] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def unique_evidence(self):
        if len({(item.frame, item.rule_id) for item in self.events}) != len(self.events):
            raise ValueError("同一帧的同一条规则只能有一条记录")
        return self


class Evidence(BaseModel):
    rule_id: str
    frame: int


class Report(BaseModel):
    """提交最终答复。诊断需引用已查询的事件。缺少证据时仅追问。"""

    kind: Literal["diagnosis", "clarification"]
    answer: str = Field(min_length=1, max_length=1500)
    evidence: list[Evidence] = Field(max_length=8)
    drill: str | None = Field(default=None, max_length=500)


def review_tools(events: list[Event], training=None):
    @tool
    def summarize_rules() -> list[dict]:
        """需要找复盘重点或确认有哪些规则时，按规则统计决策与结果。"""
        counts = {}
        for item in events:
            stats = counts.setdefault(
                item.rule_id,
                {
                    "rule_id": item.rule_id,
                    "total": 0,
                    "mistakes": 0,
                    "unknown_decisions": 0,
                    "failed_outcomes": 0,
                },
            )
            stats["total"] += 1
            stats["mistakes"] += item.decision == "mistake"
            stats["unknown_decisions"] += item.decision == "unknown"
            stats["failed_outcomes"] += item.outcome == "failure"
        return sorted(counts.values(), key=lambda row: -row["mistakes"])[:20]

    @tool
    def inspect_events(rule_id: str) -> list[dict]:
        """查询指定规则的前 12 条逐帧证据。只有这里返回的记录能用于最终引用。"""
        matches = [item for item in events if item.rule_id == rule_id]
        return [item.model_dump() for item in sorted(matches, key=lambda e: e.frame)[:12]]

    @tool
    def training_progress() -> list[dict]:
        """查当前录像关联的训练打卡、决策合理率基线和最近复测。delta 单位是百分点。"""
        return [
            {k: v for k, v in plan.items() if k not in ("original", "retest")} for plan in training or []
        ]

    tools = [summarize_rules, inspect_events]
    if training:
        tools.append(training_progress)
    return {fn.name: fn for fn in tools}
