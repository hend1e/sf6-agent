"""The decision score only includes labeled choices, independently of outcomes."""

import re
from collections import Counter

RULES = {
    "anti_air": ("对空反应", "让训练假人随机前跳或前走。看清起跳后再出对空技，记录每轮 10 次的选择。"),
    "throw_tech": (
        "拆投判断",
        "录制近身投、打击和后退三种动作，随机播放。每轮 10 次，复查自己何时提前按了拆投。",
    ),
    "punish": ("确反时机", "录制对手收招较慢的动作。防住后用稳定的起手技确反，连续练 10 次。"),
    "corner": (
        "版边防守",
        "从版边开始，随机播放压制和后退。先防住第一段，出现间隙再试着脱离，记录 10 次选择。",
    ),
    "drive": ("斗气管理", "每轮观察 10 次资源消耗，先看剩余斗气再决定是否取消，记录进入枯竭前的选择。"),
    "impact": ("冲击应对", "让假人随机使用斗气冲击和普通技，练习确认闪光后反应，每轮记录 10 次。"),
    "defense": (
        "受击复查",
        "回看血条变化前一秒，确认是出招、移动还是防守时被打中。复现同一情况 10 次，记录应对选择。",
    ),
    "offense": (
        "进攻确认",
        "回看对方血条变化的片段，确认自己是否把握住后续机会。在训练场随机防御下练习 10 次。",
    ),
    "exchange": (
        "攻防转换",
        "回看交手前一秒，逐次标记你选择防守、移动或出招的时机。在训练场复现并记录 10 次。",
    ),
    "pressure": (
        "连续压制",
        "回放连续画面变化处，确认第一段压制后的应对。练习先防守再找空隙，共 10 次。",
    ),
}


def metric(events, rule_id=None):
    selected = [e for e in events if rule_id is None or e["rule_id"] == rule_id]
    choices = Counter(e["decision"] for e in selected)
    scored = choices["good"] + choices["mistake"]
    return {
        "total": len(selected),
        "scored": scored,
        "mistakes": choices["mistake"],
        "successes": sum(e["outcome"] == "success" for e in selected),
        "score": round(100 * choices["good"] / scored) if scored else None,
    }


def summarize(events):
    groups = []
    for rule in dict.fromkeys(e["rule_id"] for e in events):
        matching = [e for e in events if e["rule_id"] == rule]
        first = next((e for e in matching if e["decision"] == "mistake"), matching[0])
        label, drill = RULES[rule]
        groups.append(
            {
                "rule_id": rule,
                "label": label,
                "drill": drill,
                "frame": first["frame"],
                **metric(matching),
            }
        )
    groups.sort(key=lambda g: (g["mistakes"], g["total"]), reverse=True)
    result = {**metric(events), "groups": groups}
    if not groups:
        result["summary"] = "没有检测到明显变化。播放录像，在需要复查的位置添加标记。"
    elif result["mistakes"]:
        focus = groups[0]
        result["summary"] = (
            f"先练{focus['label']}。已标注 {focus['scored']} 次决策，其中 {focus['mistakes']} 次可以改进。先回看第 {focus['frame']} 帧。"
        )
    elif result["scored"]:
        result["summary"] = "已标注的选择里没有明确失误。可以复查结果不理想的片段，确认是否需要换策略。"
    else:
        result["summary"] = f"根据画面变化选出 {len(events)} 个片段。先回看并标注决策，再计算决策分。"
    return result


def comparison(baseline, events, rule):
    current = metric(events, rule)
    delta = None
    if current["score"] is not None and baseline["score"] is not None:
        delta = current["score"] - baseline["score"]
    return {
        "rule_id": rule,
        "label": RULES[rule][0],
        "before": baseline,
        "after": current,
        "delta": delta,
    }


def requested_rule(question):
    return next(
        (rule for rule, (label, _) in RULES.items() if label[:2] in question or rule in question), None
    )


def asks_unlucky(question):
    return any(w in question for w in ("结果不利", "运气", "打对了", "判断合理", "合理但", "输"))


def ground_answer(answer):
    """Verify textual references in addition to the structured evidence keys."""
    if not answer["evidence"]:
        return answer
    evidence = answer["evidence"]
    focus = next((e for e in evidence if e["decision"] == "mistake"), evidence[0])
    label, drill = RULES[focus["rule_id"]]
    text = answer["answer"]
    frames = {e["frame"] for e in evidence}
    cited = {int(n) for n in re.findall(r"(?:第\s*)?(\d+)\s*帧", text)}
    if (
        not cited
        or not cited.issubset(frames)
        or re.search(r"导致|造成|因此|所以|因为|必然|%|百分", text)
    ):
        decision = "合理" if focus["decision"] == "good" else "可改进"
        outcome = {"success": "有利", "failure": "不利", "unknown": "待确认"}[focus["outcome"]]
        text = f"第 {focus['frame']} 帧的{label}标记为「{decision}」，实际结果为「{outcome}」。"
        if focus["decision"] == "good" and focus["outcome"] == "failure":
            text += "这一处保留合理判断。可以回看出手前的画面，确认当时能看到哪些信息。"
        elif focus["decision"] == "mistake":
            text += "建议从这一段开始，回看动作出现前的准备时间。"
        answer["grounded"] = True
    for key, (name, _) in RULES.items():
        text = text.replace(key, name)
    answer["answer"] = text
    answer["drill"] = drill
    return answer


def local_answer(question, events):
    requested = requested_rule(question)
    related = [e for e in events if not requested or e["rule_id"] == requested]
    stats = summarize(related)
    if not related:
        return {
            "kind": "clarification",
            "answer": "这局还没有匹配的记录。请在回放中标出对应片段，再问我。",
            "evidence": [],
            "drill": None,
            "mode": "rules",
            "trace": [],
        }
    if not stats["scored"]:
        first = related[0]
        return {
            "kind": "clarification",
            "answer": f"先回看第 {first['frame']} 帧前后的动作。你当时想做什么？请点铅笔确认训练类型和决策质量，我会按你的标记更新分析。",
            "evidence": [first],
            "drill": None,
            "mode": "rules",
            "trace": [],
        }
    group = next(g for g in stats["groups"] if g["scored"])
    cited = sorted(
        (e for e in related if e["rule_id"] == group["rule_id"] and e["decision"] != "unknown"),
        key=lambda e: e["decision"] != "mistake",
    )[:3]
    text = stats["summary"]
    if asks_unlucky(question):
        positives = [e for e in related if e["decision"] == "good" and e["outcome"] == "failure"]
        if positives:
            cited = positives[:5]
            group = next(g for g in stats["groups"] if g["rule_id"] == cited[0]["rule_id"])
            text = f"有 {len(positives)} 次选择合理但结果不利。这些没有计作失误。先看第 {cited[0]['frame']} 帧，复查当时可用的信息。"
        else:
            text = "当前标记里没有发现选择合理但结果不利的片段。" + text
    return {
        "kind": "diagnosis" if stats["scored"] else "clarification",
        "answer": text,
        "evidence": cited,
        "drill": group["drill"],
        "mode": "rules",
        "trace": [
            {"tool": "summarize_rules", "result": stats["groups"]},
            {"tool": "inspect_events", "args": {"rule_id": group["rule_id"]}, "result": cited},
        ],
    }
