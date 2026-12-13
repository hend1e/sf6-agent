"""Match real observations to playback windows without inferring decision quality."""

from collections import Counter

from .coaching import RULES, summarize


def observation(event):
    if event["decision"] == "mistake":
        return RULES[event["rule_id"]][0] + " · 已标记可改进"
    if event["decision"] == "good":
        return RULES[event["rule_id"]][0] + " · 已标记合理"
    if event.get("source") == "hud":
        return "疑似我方受击" if event["rule_id"] == "defense" else "疑似对方受击"
    if event.get("source") == "motion":
        return "连续画面变化" if event["rule_id"] == "pressure" else "明显画面变化"
    return RULES[event["rule_id"]][0] + " · 待确认"


def priority(event):
    if event["decision"] == "mistake":
        return (0, 0)
    if event.get("source") == "hud":
        return (1 if event["rule_id"] == "defense" else 2, -(event.get("bar_drop") or 0))
    return (3, -(event.get("motion") or 0))


def highlights(events, fps, limit=3):
    # Avoid replaying a single exchange three times in the first report.
    selected = []
    for event in sorted(events, key=priority):
        if all(abs(event["frame"] - prior["frame"]) >= fps * 4 for prior in selected):
            selected.append(event)
            if len(selected) == limit:
                break
    return selected


def clip_for(row, event):
    meta = row["meta"]
    at = event["frame"] / meta["fps"]
    return {
        "recording_id": str(row["id"]),
        "title": row["title"],
        "revision": row["revision"],
        "frame": event["frame"],
        "rule_id": event["rule_id"],
        "label": observation(event),
        "at": round(at, 3),
        "start": round(max(0, at - 3), 3),
        "end": round(min(meta["duration"], at + 3), 3),
    }


def visual_summary(events):
    counts = Counter(observation(e) for e in events)
    return "、".join(f"{label} {n} 处" for label, n in counts.items())


def recording_report(events, meta):
    report = summarize(events)
    pending = [e for e in events if e["decision"] == "unknown" and e.get("source") in ("hud", "motion")]
    report["highlights"] = [
        {"frame": e["frame"], "rule_id": e["rule_id"], "label": observation(e)}
        for e in highlights(pending, meta["fps"])
    ]
    if pending and not report["scored"]:
        report["summary"] = f"画面初筛发现{visual_summary(pending)}。回看并确认决策后可计算合理率。"
    return report


def preview_answer(row, events):
    selected = highlights(events, row["meta"]["fps"])
    first = selected[0]
    seconds = round(first["frame"] / row["meta"]["fps"], 1)
    check = {
        "defense": "先看血条变化前的动作，确认你当时在移动、出招还是防守。若连续受击，先找第一下。",
        "offense": "先看对方血条变化前的起手，再回看命中后是否有机会继续进攻。",
        "pressure": "先看连续变化开始前谁在行动，确认中间是否出现过可以防守的间隙。",
    }.get(first["rule_id"], "先看画面变化前双方的位置和出招顺序，确认这段是否发生了攻防转换。")
    return {
        "kind": "preview",
        "mode": "rules",
        "evidence": selected,
        "drill": None,
        "answer": f"按你选择的 {row['side']} 视角，筛出{visual_summary(events)}。"
        f"建议从 {int(seconds // 60):02d}:{seconds % 60:04.1f} 开始复查。{check}",
        "trace": [
            {
                "tool": "select_highlights",
                "result": [{"frame": e["frame"], "label": observation(e)} for e in selected],
            }
        ],
    }


def asks_daily(question):
    if any(term in question for term in ("这局", "这一局", "这场", "这段")):
        return False
    return any(day in question for day in ("今天", "今日")) and any(
        word in question
        for word in (
            "问题",
            "复盘",
            "失误",
            "打得",
            "改进",
            "分析",
            "打的",
            "练什么",
            "哪里错",
            "弱点",
        )
    )


def daily_report(rows):
    if not rows:
        return {
            "mode": "rules",
            "answer": "今天还没有解析完成的实战上传。上传一段对局后就能回看重点。",
            "clips": [],
        }
    mistakes = Counter()
    candidates = []
    scored = 0
    ranked = []
    for row in rows:
        scored += row["report"]["scored"]
        relevant = []
        for event in row["events"]:
            if event["decision"] == "mistake":
                mistakes[event["rule_id"]] += 1
            elif event["decision"] == "unknown" and event.get("source") in ("hud", "motion"):
                candidates.append(event)
            else:
                continue
            relevant.append(event)
        for i, event in enumerate(highlights(relevant, row["meta"]["fps"])):
            ranked.append((row, event, i))
    lines = [f"今天上传的 {len(rows)} 段实战录像中，已标注 {scored} 次决策。"]
    if mistakes:
        lines.append(
            "可改进的选择集中在"
            + "、".join(f"{RULES[k][0]} {n} 次" for k, n in mistakes.most_common(3))
            + "。"
        )
        lines.append(RULES[mistakes.most_common(1)[0][0]][1])
    elif scored:
        lines.append("已标记的决策中没有可改进项。")
    if candidates:
        lines.append("尚待核对的片段包括" + visual_summary(candidates) + "。")
    elif not scored:
        lines.append("没有足够的画面线索，请在复盘台标记需要复查的位置。")
    ranked.sort(
        key=lambda item: (
            priority(item[1])[0],
            item[2],
            -mistakes[item[1]["rule_id"]],
            priority(item[1])[1],
        )
    )
    return {
        "mode": "rules",
        "answer": "\n".join(lines),
        "clips": [clip_for(row, e) for row, e, _ in ranked[:3]],
    }
