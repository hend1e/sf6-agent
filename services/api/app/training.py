"""Resolve training evidence in the scope of the open recording."""

from .coaching import requested_rule


def asks_progress(question):
    return any(
        word in question
        for word in (
            "进步",
            "进展",
            "进度",
            "复测",
            "提升",
            "改善",
            "退步",
            "上次",
            "训练前",
            "打卡",
            "练得",
            "练习效果",
        )
    )


async def training_snapshot(pool, recording, question):
    # On a retest, compare this specific recording, even when newer ones exist.
    rows = await pool.fetch(
        """SELECT t.*, recent.id AS retest, recent.report->'groups' AS groups
        FROM training t
        LEFT JOIN LATERAL (
            SELECT id,report FROM recordings
            WHERE parent_task=t.id AND status='done' AND (t.recording_id=$1 OR id=$1)
            ORDER BY created_at DESC LIMIT 1
        ) recent ON true
        WHERE (t.recording_id=$1 OR t.id=$2) AND ($3::text IS NULL OR t.rule_id=$3) AND t.owner_id=$4
        ORDER BY (t.id IS NOT DISTINCT FROM $2) DESC, recent.id IS NOT NULL DESC, t.created_at DESC""",
        recording["id"],
        recording["parent_task"],
        requested_rule(question),
        recording["owner_id"],
    )
    plans = []
    for row in rows:
        group = next((g for g in row["groups"] or [] if g["rule_id"] == row["rule_id"]), {})
        before, after = row["baseline"]["score"], group.get("score")
        plans.append(
            {
                "rule_id": row["rule_id"],
                "label": row["title"],
                "reps": row["reps"],
                "goal": row["goal"],
                "before": before,
                "before_count": row["baseline"]["scored"],
                "after": after,
                "after_count": group.get("scored", 0),
                "delta": after - before if after is not None and before is not None else None,
                "original": str(row["recording_id"]),
                "retest": str(row["retest"]) if row["retest"] else None,
            }
        )
    return plans


def progress_answer(plans, analysis=None):
    answer = "这段录像还没有对应的训练计划。先标注一次决策，再从报告加入训练。"
    if plans:
        plan = plans[0]
        if not plan["before_count"]:
            answer = "请回到原录像补充同类决策标记，恢复训练基线。"
        elif not plan["retest"]:
            answer = "已有训练基线。完成练习后，在训练计划里新增一次复测，就能比较决策变化。"
        elif not plan["after_count"]:
            answer = f"请在复测录像中标注「{plan['label']}」的决策，才能与训练前比较。"
        elif plan["delta"] == 0:
            answer = f"{plan['label']}的决策合理率与训练前持平。继续记录同类选择，观察后续变化。"
        else:
            direction = "提高" if plan["delta"] > 0 else "下降"
            answer = f"{plan['label']}的决策合理率比训练前{direction}了 {abs(plan['delta'])} 个百分点。建议再复测一局，看看变化是否稳定。"
    if analysis:
        evidence = analysis["evidence"]
        focus = next((e for e in evidence if e["decision"] == "mistake"), None)
        if focus:
            answer += f" 本局第 {focus['frame']} 帧标记为可改进，可以先回看当时的选择。"
        return {**analysis, "kind": "progress", "answer": answer, "drill": None}
    return {
        "kind": "progress",
        "answer": answer,
        "mode": "rules",
        "evidence": [],
        "drill": None,
        "trace": [{"tool": "training_progress", "args": {}, "result": plans}],
    }
