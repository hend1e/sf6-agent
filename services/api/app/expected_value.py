"""What-if calculations using the project's uncalibrated ev_v0.1 matrix."""

import json
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, model_validator

DATA = json.loads(Path(__file__).with_name("payoffs.json").read_text(encoding="utf-8"))
SCENARIOS = DATA["scenarios"]
LABELS = {
    "block": "防御",
    "3f": "快速普通技",
    "backdash": "后撤步",
    "delay_tech": "延迟拆投",
    "reversal": "无敌反击",
    "forward_jump": "前跳",
    "jump_out": "跳出版边",
    "drive_reversal": "斗气反击",
    "punish": "确反",
    "anti_air": "普通技对空",
    "dp": "升龙对空",
    "parry": "斗气招架",
    "quick_rise": "原地起身",
    "back_rise": "后滚起身",
    "no_rise": "延迟起身",
    "meaty": "压起身打击",
    "throw": "投",
    "shimmy": "后撤诱拆",
    "delayed_meaty": "延迟打击",
    "whiff_punish": "抓空挥",
    "drive_impact": "斗气冲击",
    "frame_trap": "帧陷阱",
    "jump_attack": "跳入攻击",
    "empty_jump_throw": "空跳投",
    "jump_back": "后跳",
    "dr_strike": "突进打击",
    "dr_throw": "突进投",
    "dr_low": "突进下段",
    "dr_overhead": "突进中段",
    "safe_jump": "安全跳",
}
router = APIRouter(prefix="/api/v1/ev")


class Simulation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: str
    choice: str
    weights: dict[str, Annotated[int, Field(ge=0, le=1000, strict=True)]]

    @model_validator(mode="after")
    def check_inputs(self):
        spec = SCENARIOS.get(self.scenario)
        if not spec or self.choice not in spec["payoffs"]:
            raise ValueError("请选择有效的情景和动作")
        if self.weights.keys() != spec["weights"].keys() or not sum(self.weights.values()):
            raise ValueError("请为每种对手动作填写权重，至少一项大于零")
        return self


@router.get("/scenarios")
def scenarios():
    return {**DATA, "labels": LABELS, "calibrated": False}


@router.post("/calculate")
def calculate(body: Simulation):
    spec = SCENARIOS[body.scenario]
    total = sum(body.weights.values())
    weighted = {
        choice: sum(values[action] * count for action, count in body.weights.items())
        for choice, values in spec["payoffs"].items()
    }
    best = max(weighted.values())
    difference = best - weighted[body.choice]
    return {
        "version": DATA["version"],
        "calibrated": False,
        "scenario": body.scenario,
        "choice": body.choice,
        "weights": body.weights,
        "gap": round(difference / total, 1),
        "within_margin": difference <= DATA["tie_margin"] * total,
        "ranking": [
            {"choice": choice, "ev": round(value / total, 1)}
            for choice, value in sorted(weighted.items(), key=lambda pair: -pair[1])
        ],
    }


def asks_ev(question):
    return any(term in question.lower() for term in ("ev", "期望值", "预期收益", "收益差", "情景试算"))


def explain_simulation(events):
    candidates = [e for e in events if e.get("simulation")]
    if len(candidates) != 1:
        return {
            "kind": "clarification",
            "mode": "rules",
            "drill": None,
            "trace": [],
            "answer": "请选择要比较的关键帧，再点「解释这次试算」。"
            if candidates
            else "这段还没有试算。点片段旁的铅笔，选择「添加情景试算」，填好动作权重并保存。",
            "evidence": candidates[:8],
        }
    event = candidates[0]
    body = Simulation.model_validate(event["simulation"])
    result = calculate(body)
    top = result["ranking"][0]
    selected = next(item for item in result["ranking"] if item["choice"] == body.choice)
    scenario = SCENARIOS[body.scenario]["label"]
    comparison = (
        f"与最高值相差 {result['gap']:g} HP，排序第一的是{LABELS[top['choice']]}（{top['ev']:g} HP）。"
        if result["gap"]
        else "这一选择在当前权重下达到了最高期望值。"
    )
    weights = [{"action": LABELS[key], "weight": weight} for key, weight in body.weights.items()]
    return {
        "kind": "simulation",
        "mode": "rules",
        "drill": None,
        "answer": f"第 {event['frame']} 帧 · {scenario}。按已保存的权重，{LABELS[body.choice]}的期望收益为 {selected['ev']:g} HP。{comparison}示例收益表尚待实测校准。",
        "evidence": [event],
        "weights": weights,
        "trace": [{"tool": "calculate_ev", "args": {"frame": event["frame"]}, "result": result}],
    }
