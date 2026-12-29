"""Cross-stage regression tests for visibility, routing, and AI answer semantics."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "core"))

import decisions as D
from executor import Journal
import progress
import scan_tree
from safety import MARKER_FIELDS, encode_tsv
import ui


class DecisionPipeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=PROJECT, prefix=".organizer-test-pipeline-")
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.root = base / "disk"
        self.node = self.root / "下载"
        self.state = self.root / "_organize"
        self.probe = self.state / "probe"
        self.answers = base / "answers.json"
        self.node.mkdir(parents=True)
        self.probe.mkdir(parents=True)
        env = patch.dict(os.environ, LOCALAPPDATA=str(base / "local"), XDG_STATE_HOME=str(base / "state"))
        env.start()
        self.addCleanup(env.stop)
        self.policy = {"rules": str(PROJECT / "rules" / "default.json")}
        self.save(self.state / "policy.json", self.policy)

    @staticmethod
    def save(path, value):
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def record(self, groups, items, solo=(), uncertain=()):
        for prefix, fields in (
            ("probe", {"action": "split"}),
            ("units", {"total_units": len(items), "confirmed_units": [{"path": p} for p in items]}),
            ("group", {"groups": groups, "solo_units": solo, "uncertain": uncertain})
        ):
            self.save(self.probe / (prefix + "_in.json"), dict(path=str(self.node), **fields))

    def decide(self):
        data = D.evaluate_root(self.root, reuse_existing=True, quiet=True)
        self.save(self.state / "decisions.json", data)
        return data

    def board(self):
        return ui.board_for_root(Journal(self.root))

    def test_listing_shared_by_count_shape_summary_and_board(self):
        folder = self.node / "package"
        folder.mkdir()
        (folder / "item.dat").touch()
        self.record([dict(name="QX991", units=["package"])], ["package"])
        original = os.scandir
        reads = []

        def counted(path):
            if Path(path) == folder:
                reads.append(str(path))
            return original(path)

        with patch.object(os, "scandir", counted):
            first = self.decide()
            self.assertEqual(len(reads), 1)
            second = self.decide()
            self.assertEqual(len(reads), 2)
            self.assertEqual(first["nameSummary"], second["nameSummary"])
            self.assertEqual(first["aiQuestions"], second["aiQuestions"])
            self.board()
            self.assertEqual(len(reads), 3)
            (folder / "more.mp4").touch()
            changed = self.decide()
            self.assertEqual(len(reads), 4)
            self.assertIn("more.mp4", changed["aiQuestions"][0]["sampleFiles"])
            self.assertNotEqual(first["aiQuestions"][0]["observationId"],
                                changed["aiQuestions"][0]["observationId"])

    def test_slow_first_member_does_not_drop_later_group_members(self):
        members = ['alpha', 'beta']
        for name in members:
            (self.node / name).mkdir()
            (self.node / name / 'notes.txt').touch()
        self.record([dict(name='collection', units=members)], members)
        first = self.decide()
        original = D.content_shape
        clock = 0

        def slow_shape(*args, **kwargs):
            nonlocal clock
            result = original(*args, **kwargs)
            clock += 2
            return result

        with patch('time.monotonic', lambda: clock), patch.object(D, 'content_shape', slow_shape):
            second = self.decide()
        self.assertEqual(first['nodes'][0]['groups'][0]['shape']['total'], 2)
        self.assertEqual(first['aiQuestions'], second['aiQuestions'])

    def test_only_related_catalog_changes_expire_rule_backed_answer(self):
        for name in ("影视", "学习资料"):
            (self.root / name).mkdir()
        (self.node / "clip.mp4").touch()
        self.record([dict(name="电影剪辑教程", units=["clip.mp4"])], ["clip.mp4"])
        data = self.decide()
        q = data["aiQuestions"][0]
        reply = {k: q[k] for k in D.ANSWER_ID_FIELDS}
        reply.update(mode="move", target="学习资料", hypothesis="tutorial",
                     verification=dict(method="inspect", findings="lesson"),
                     confirmation=dict(holds=True, confidence="high"))
        self.save(self.answers, [reply])
        D.apply_answers(data["nodes"], self.answers, data["zones"])
        self.save(self.state / "decisions.json", data)
        (self.root / "ZQ099").mkdir()
        self.assertEqual(self.board()["matchedAnswers"], 1)
        repeat = self.decide()
        self.assertNotEqual(repeat["contextId"], data["contextId"])
        self.assertEqual(repeat["aiQuestions"][0]["observationId"], q["observationId"])
        self.assertEqual(repeat["aiQuestions"][0]["status"], "confirmed")
        (self.root / "另一组学习资料").mkdir()
        self.assertEqual(self.board()["matchedAnswers"], 0)
        self.assertEqual(self.decide()["aiQuestions"][0]["status"], "stale")

    def test_policy_group_and_protection_edits_invalidate_cached_context(self):
        (self.node / "clip.mp4").touch()
        group = dict(name="QX991", why="one", units=["clip.mp4"])
        self.record([group], ["clip.mp4"])
        before = self.decide()["aiQuestions"][0]
        self.record([{**group, "why": "two"}], ["clip.mp4"])
        reason = self.decide()["aiQuestions"][0]
        self.assertNotEqual(before["observationId"], reason["observationId"])
        self.policy["nested_protection"] = [{"no_touch": "other"}]
        self.save(self.state / "policy.json", self.policy)
        protected = self.decide()["aiQuestions"][0]
        self.assertNotEqual(protected["observationId"], reason["observationId"])
        marker = dict(path=str(self.root / "unrelated"), kind="SECRET", by="user", note="", ts="")
        (self.state / "markers.tsv").write_bytes(encode_tsv([marker], MARKER_FIELDS))
        self.assertNotEqual(protected["observationId"], self.decide()["aiQuestions"][0]["observationId"])

    def test_marking_one_member_withdraws_old_group_metadata_from_all_outputs(self):
        for name in ("public.txt", "private.txt", "safe.txt"):
            (self.node / name).touch()
        self.record([{"name": "private-title", "why": "private-note",
                      "units": ["public.txt", {"unit": "private.txt"}]}],
                    ["public.txt", "private.txt", "safe.txt"], solo=["safe.txt"])
        old = self.decide()
        self.assertIn("private-note", json.dumps(old))
        for kind in ("SECRET", "FOREIGN"):
            marker = dict(path=str(self.node / "private.txt"), kind=kind, by="user", note="", ts="")
            (self.state / "markers.tsv").write_bytes(encode_tsv([marker], MARKER_FIELDS))
            self.save(self.state / "decisions.json", old)
            page = ui.render_html(self.root, self.board())
            fresh = self.decide()
            for output in (page, json.dumps(fresh)):
                self.assertIn("safe.txt", output)
                for text in ("private.txt", "private-title", "private-note"):
                    self.assertNotIn(text, output)

    def test_standalone_units_survive_coverage_and_legacy_snapshot(self):
        files = ["one.dat", "two.dat", "three.dat"]
        for f in files:
            (self.node / f).touch()
        self.record([{"name": "batch", "units": files[:1]}], files,
                    solo=[{"path": files[1]}], uncertain=[{"unit": files[2]}])
        self.save(self.state / "decisions.json", {"summary": {"total": 1, "keep": 1}})
        self.assertNotEqual(progress.collect_snapshot(self.root)["nextStep"]["id"], "no_changes")
        data = self.decide()
        rows = data["nodes"][0]["groups"]
        self.assertEqual([g["origin"] for g in rows], ["group", "solo", "uncertain"])
        self.assertEqual(data["summary"]["total"], 3)
        self.assertIn(rows[2]["id"], [q["groupId"] for q in data["aiQuestions"]])
        cards = self.board()["nodes"][0]["groups"]
        self.assertEqual([g["id"] for g in cards], [g["id"] for g in rows])
        self.assertTrue(cards[2]["suggest"]["needsCheck"])
        self.assertTrue(cards[2]["units"][0]["source"])
        self.assertEqual(progress.collect_snapshot(self.root)["nextStep"]["id"], "prepare_review")

    def test_same_group_produces_same_review_regardless_of_order(self):
        (self.root / "影视").mkdir()
        for folder, child in [("media", "movie.mp4"), ("install", "program.exe")]:
            (self.node / folder).mkdir()
            (self.node / folder / child).touch()
        observations = []
        for units in (["media", "install"], ["install", "media"]):
            self.record([dict(name="电影资源", units=units)], units)
            data = self.decide()
            g = data["nodes"][0]["groups"][0]
            self.assertEqual(g["shape"]["memberKinds"], ["installer", "media"])
            self.assertEqual(g["suggest"]["mode"], "keep")
            self.assertTrue(g["suggest"]["needsCheck"])
            observations.append(data["aiQuestions"][0]["observationId"])
        self.assertEqual(*observations)

    def test_mapping_changes_override_existing_board_snapshot(self):
        for name in ("培训库", "学习资料"):
            (self.root / name).mkdir()
        (self.node / "a.mp4").touch()
        self.record([dict(name="编程课程", units=["a.mp4"])], ["a.mp4"])
        self.decide()
        self.assertEqual(self.board()["nodes"][0]["groups"][0]["suggest"]["label"], "学习资料")
        self.policy["mapping"] = {"video_course": "培训库"}
        self.save(self.state / "policy.json", self.policy)
        self.assertEqual(self.board()["nodes"][0]["groups"][0]["suggest"]["label"], "培训库")

    def test_conflicting_purposes_and_destination_ownership_require_review(self):
        for path in ("影视", "个人/课程", "单位/课程", "学习资料"):
            (self.root / path).mkdir(parents=True)
        (self.node / "file.mp4").touch()
        self.record([dict(name="电影剪辑教程", units=["file.mp4"])], ["file.mp4"])
        data = self.decide()
        self.assertEqual(data["aiQuestions"][0]["trigger"], "ambiguous")
        self.assertIn("学习资料", data["aiQuestions"][0]["candidateLabels"])
        state = D.new_decision_rules()
        D._boot_rules(self.root, decision_rules=state, quiet=True)
        for count in (1, 100):
            zones = [dict(path="p", label="个人/课程", depth=2, files=count),
                     dict(path="w", label="单位/课程", depth=2, files=5)]
            pick = D.suggest_group("课程录像", "下载", zones, decision_rules=state)
            self.assertEqual(pick["mode"], "keep")
            self.assertEqual(D.needs_ai(pick), "ambiguous")

    def test_new_candidate_invalidates_confirmed_answer_in_board_and_cli(self):
        (self.node / "sample.mp4").touch()
        (self.root / "普通归档").mkdir()
        self.record([dict(name="ZQ912", units=["sample.mp4"])], ["sample.mp4"])
        data = self.decide()
        q = data["aiQuestions"][0]
        reply = {k: q[k] for k in D.ANSWER_ID_FIELDS}
        reply.update(mode="move", target="普通归档", hypothesis="example",
                     verification=dict(method="inspect", findings="video"),
                     confirmation=dict(holds=True, confidence="high"))
        self.save(self.answers, [reply])
        D.apply_answers(data["nodes"], self.answers, data["zones"])
        self.save(self.state / "decisions.json", data)
        self.assertEqual(self.decide()["aiQuestions"][0]["status"], "confirmed")
        self.assertEqual(self.board()["matchedAnswers"], 1)
        (self.root / "专业库").mkdir()
        self.assertEqual(self.board()["matchedAnswers"], 0)
        self.assertEqual(self.decide()["aiQuestions"][0]["status"], "stale")

    def test_empty_course_destination_and_tutorial_are_not_model_weights(self):
        (self.root / "课程").mkdir()
        (self.node / "lesson.mp4").touch()
        self.record([dict(name="LoRA 入门教程", units=["lesson.mp4"])], ["lesson.mp4"])
        data = self.decide()
        group = data["nodes"][0]["groups"][0]
        self.assertEqual(group["shape"]["kind"], "media")
        self.assertEqual(group["suggest"]["targetLabel"], "课程")
        self.assertNotIn("userDecision", group["suggest"])
        (self.node / "weights.gguf").touch()
        self.record([dict(name="LoRA 入门教程", units=["weights.gguf"])], ["weights.gguf"])
        self.assertTrue(self.decide()["nodes"][0]["groups"][0]["suggest"]["userDecision"])

    def test_partial_layout_retains_safety_but_requires_review(self):
        disk = scan_tree.classify([dict(name="only.vmdk", dir=False)], 0, False)
        self.assertEqual((disk["kind"], disk["status"]), ("vm", "review"))
        unity = scan_tree.classify([dict(name="demo.exe", dir=False),
                                    dict(name="demo_Data", dir=True)], 0, False)
        self.assertEqual((unity["basis"], unity["status"]), ("unity", "review"))

    def test_explicit_keep_resolves_uncertain_and_allows_completion(self):
        (self.node / "file.txt").touch()
        self.record([], ["file.txt"], uncertain=["file.txt"])
        data = self.decide()
        self.assertFalse(progress.collect_snapshot(self.root)["stages"]["s6"]["ok"])
        q = data["aiQuestions"][0]
        reply = {k: q[k] for k in D.ANSWER_ID_FIELDS}
        reply.update(placement={"action": "keep"}, hypothesis="check",
                     verification=dict(method="read", findings="valid"),
                     confirmation=dict(holds=True, confidence="high"))
        self.save(self.answers, [reply])
        D.apply_answers(data["nodes"], self.answers, data["zones"])
        self.save(self.state / "decisions.json", data)
        self.assertEqual(self.decide()["summary"]["needCheck"], 0)
        snap = progress.collect_snapshot(self.root)
        self.assertEqual(snap["nextStep"]["id"], "no_changes")
        self.assertTrue(snap["stages"]["s6"]["ok"])

    def response(self, **fields):
        sg = dict(mode="move", target="old", targetLabel="old", needsCheck=True)
        row = dict(id="g", name="group", observationId="o", suggest=sg)
        nodes = [dict(id="n", name="node", groups=[row])]
        reply = dict(nodeId="n", groupId="g", observationId="o", hypothesis="fixture",
                     verification=dict(method="sample", findings="checked"),
                     confirmation=dict(holds=True, confidence="high"))
        reply.update(fields)
        self.save(self.answers, [reply])
        D.apply_answers(nodes, self.answers, [dict(path="path", label="existing")], root=self.root)
        return sg

    def test_unverified_or_implicit_answers_cannot_replace_target(self):
        for fields in [dict(target="existing", confirmation=dict(holds=False)),
                       dict(target="existing", confirmation=dict(holds=True, confidence="low")),
                       dict(target="existing", verification={}), dict(mode="uncertain"),
                       dict(category="video", label="课程"), dict(category="video", label="existing"),
                       dict(mode="new", newName="../bad"), dict(mode="move", target="unknown"),
                       dict(mode="keep", target="existing")]:
            with self.subTest(fields=fields):
                result = self.response(**fields)
                self.assertEqual((result["mode"], result["target"]), ("move", "old"))
                self.assertTrue(result["needsCheck"])
                self.assertNotIn("newName", result)

    def test_explicit_intent_replaces_all_previous_target_fields(self):
        for mode, fields in [("keep", {}), ("new", {"newName": "新分类"}),
                             ("move", {"target": "existing"})]:
            result = self.response(mode=mode, **fields)
            self.assertFalse(result["needsCheck"])
            self.assertEqual(result["mode"], mode)
            if mode == "move":
                self.assertEqual(result["target"], "path")
            else:
                self.assertNotIn("target", result)
                self.assertNotIn("targetLabel", result)
        self.assertFalse((self.root / "新分类").exists())


if __name__ == "__main__":
    unittest.main()
