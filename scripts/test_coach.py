"""Offline regression tests for the evidence, scoring, and tool loop."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from langchain_core.messages import AIMessage
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "api"))

from app.agent import ReviewLimit, run_review
from app.coaching import ground_answer, local_answer, metric
from app.evidence import (
    clip_for,
    daily_report,
    highlights,
    preview_answer,
    recording_report,
)
from app.expected_value import Simulation, calculate
from app.review import ReviewRequest
from app.training import progress_answer
from app.videos import MAX_BYTES

GOOD = {"rule_id": "anti_air", "frame": 68, "decision": "good", "outcome": "failure"}
BAD = {"rule_id": "anti_air", "frame": 270, "decision": "mistake", "outcome": "success"}
UNKNOWN = {**GOOD, "frame": 320, "decision": "unknown"}


class Scoring(unittest.TestCase):
    def test_upload_limit_is_five_gibibytes(self):
        self.assertEqual(MAX_BYTES, 5 * 1024**3)

    def test_decision_and_outcome_are_independent(self):
        result = metric([GOOD, BAD, UNKNOWN])
        self.assertEqual((result["score"], result["scored"], result["successes"]), (50, 2, 1))
        self.assertEqual(local_answer("哪些判断合理但结果不利？", [GOOD, BAD])["evidence"], [GOOD])
        self.assertIsNone(local_answer("练什么", [UNKNOWN])["drill"])

    def test_invalid_text_replaced_using_verified_reference(self):
        for text in ["第 68 帧导致失败", "第 999 帧可改进", "命中率 75%"]:
            report = ground_answer({"answer": text, "evidence": [GOOD]})
            self.assertIn("第 68 帧", report["answer"])
            self.assertIn("合理", report["answer"])
            self.assertNotIn("导致", report["answer"])

    def test_progress_uses_points_and_selected_evidence(self):
        plan = {"label": "对空", "before_count": 4, "after_count": 4, "retest": "demo", "delta": 50}
        reply = progress_answer([plan], {"answer": "提升 50%", "evidence": [BAD]})
        self.assertIn("50 个百分点", reply["answer"])
        self.assertIn("第 270 帧", reply["answer"])

    def test_weights_are_relative_and_nonzero(self):
        weights = {"jump_attack": 7, "empty_jump_throw": 2, "jump_back": 1}
        for scale in (1, 10):
            body = Simulation(
                scenario="jump_in", choice="anti_air", weights={k: v * scale for k, v in weights.items()}
            )
            result = calculate(body)
            self.assertEqual(result["ranking"][0], {"choice": "anti_air", "ev": 1020})
            self.assertFalse(result["calibrated"])
        with self.assertRaises(ValidationError):
            Simulation(scenario="jump_in", choice="anti_air", weights=dict.fromkeys(weights, 0))


class UploadEvidence(unittest.TestCase):
    def recording(self, key, events):
        meta = {"fps": 30, "duration": 20}
        return {
            "id": key,
            "title": key,
            "revision": 0,
            "meta": meta,
            "side": "P1",
            "events": events,
            "report": recording_report(events, meta),
        }

    def test_unconfirmed_candidates_are_ranked_and_not_scored(self):
        motion = {**UNKNOWN, "frame": 125, "source": "motion", "rule_id": "exchange", "motion": 35}
        drop = {**UNKNOWN, "frame": 120, "source": "hud", "rule_id": "defense", "bar_drop": 0.13}
        events = [motion, drop, {**drop, "frame": 399, "bar_drop": 0.2}]
        row = self.recording("upload", events)
        self.assertIsNone(row["report"]["score"])
        self.assertEqual([e["frame"] for e in highlights(events, 30)], [399, 120])
        self.assertEqual(preview_answer(row, events)["kind"], "preview")
        self.assertIn("疑似我方受击 2 处", row["report"]["summary"])

    def test_clips_are_bounded_and_daily_report_prioritizes_marked_mistakes(self):
        video = self.recording("first", [BAD, GOOD])
        other = self.recording("second", [{**UNKNOWN, "rule_id": "offense", "source": "hud"}])
        self.assertEqual(clip_for(video, {**GOOD, "frame": 0})["start"], 0)
        self.assertEqual(clip_for(video, {**GOOD, "frame": 599})["end"], 20)
        summary = daily_report([other, video])
        self.assertEqual([c["recording_id"] for c in summary["clips"]], ["first", "second"])
        self.assertIn("对空反应 1 次", summary["answer"])
        self.assertEqual(daily_report([])["clips"], [])
        self.assertEqual(self.recording("static", [])["report"]["highlights"], [])


class ToolLoop(unittest.IsolatedAsyncioTestCase):
    async def simulate(self, calls):
        responses = iter(calls)

        class Model:
            def bind_tools(self, tools):
                return self

            async def ainvoke(self, messages):
                batch = next(responses)
                if isinstance(batch, tuple):
                    batch = [batch]
                return AIMessage(
                    content="",
                    tool_calls=[
                        {"name": name, "args": args, "id": f"{len(messages)}-{i}"}
                        for i, (name, args) in enumerate(batch)
                    ],
                )

        with (
            patch.dict("os.environ", {"LLM_PROVIDER": "ollama"}),
            patch("app.agent.ChatOllama", return_value=Model()),
        ):
            return await run_review(ReviewRequest(question="这一帧该怎么练？", events=[GOOD, UNKNOWN]))

    async def test_graph_rejects_fabricated_and_unlabeled_evidence(self):
        def report(frame):
            return (
                "Report",
                {
                    "kind": "diagnosis",
                    "answer": "复查对空",
                    "evidence": [{"rule_id": "anti_air", "frame": frame}],
                },
            )

        answer = await self.simulate(
            [("inspect_events", {"rule_id": "anti_air"}), report(999), report(320), report(68)]
        )
        self.assertEqual(answer["rounds"], 4)
        self.assertEqual(answer["evidence"], [GOOD])
        self.assertTrue(all("error" in step["result"] for step in answer["trace"][1:3]))

    async def test_batch_of_read_only_tools_and_correction(self):
        report = {
            "kind": "diagnosis",
            "answer": "复查第 68 帧",
            "evidence": [{"rule_id": "anti_air", "frame": 68}],
        }
        invalid = {**report, "evidence": [{"rule_id": "anti_air", "frame": 1}]}
        answer = await self.simulate(
            [
                [("summarize_rules", {}), ("inspect_events", {"rule_id": "anti_air"})],
                ("Report", invalid),
                ("Report", report),
            ]
        )
        self.assertEqual(answer["rounds"], 3)
        self.assertEqual(answer["trace"][2]["result"]["available"], report["evidence"])
        self.assertEqual(answer["evidence"], [GOOD])

    async def test_loop_stops_after_six_bad_calls(self):
        with self.assertRaises(ReviewLimit):
            await self.simulate([("missing", {})] * 6)


if __name__ == "__main__":
    unittest.main()
