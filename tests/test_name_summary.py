import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CORE = Path(__file__).resolve().parents[1] / "core"
sys.path.insert(0, str(CORE))
from name_summary import summarize_directories, summarize_sources


class TestNameSummary(unittest.TestCase):
    def test_standalone_summary_respects_inherited_exclusions(self):
        from safety import MARKER_FIELDS, encode_tsv
        with tempfile.TemporaryDirectory(dir=CORE.parent) as temp:
            root = Path(temp).resolve()
            visible, foreign = root / 'public', root / 'third-party'
            visible.mkdir()
            foreign.mkdir()
            (visible / 'example.txt').touch()
            secret = visible / 'hidden.txt'
            secret.touch()
            (foreign / 'personal.txt').touch()
            state = root / '_organize'
            state.mkdir()
            (state / 'markers.tsv').write_bytes(encode_tsv([
                dict(path=str(path), kind=kind, by='user', note='', ts='')
                for path, kind in [(secret, 'SECRET'), (foreign, 'FOREIGN')]
            ], MARKER_FIELDS))
            result = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(CORE / 'name_summary.py'),
                                     str(visible), str(foreign)], capture_output=True, encoding='utf-8', check=True,
                                    env=dict(os.environ, LOCALAPPDATA=str(root / 'local'),
                                             XDG_STATE_HOME=str(root / 'state')))
            self.assertEqual(json.loads(result.stdout)['directories'][0]['count'], 1)
            self.assertIn('example.txt', result.stdout)
            for name in ('hidden.txt', 'third-party', 'personal.txt'):
                self.assertNotIn(name, result.stdout + result.stderr)

    def test_cross_directory_disjoint_episode_ranges_and_seasons(self):
        with tempfile.TemporaryDirectory() as temp:
            a, b = Path(temp) / "a", Path(temp) / "b"
            a.mkdir(); b.mkdir()
            for n in (1, 2, 5, 7):
                (a / f"Drama S01E{n:02}.mkv").touch()
            for n in (20, 21, 23):
                (b / f"Drama S01E{n:02}.mkv").touch()
            for n in (1, 2):
                (b / f"Drama S02E{n:02}.mkv").touch()
            result = summarize_directories([a, b])
            patterns = {x["pattern"]: x for x in result["patternsAcrossDirectories"]}
            s1 = patterns["drama s01e{episode}.mkv"]
            self.assertEqual(s1["ranges"], [[1, 2], [5, 5], [7, 7], [20, 21], [23, 23]])
            self.assertEqual([d["count"] for d in s1["directories"]], [4, 3])
            self.assertIn("drama s02e{episode}.mkv", patterns)
            self.assertLessEqual(len(json.dumps(result)), 5000)

    def test_episode_variants_stay_separate(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for n in (1, 2):
                (root / f"Drama S01E{n:02}.mkv").touch()
                (root / f"Drama S01E{n:02} (1080p).mkv").touch()
                (root / f"Drama S01E{n:02} zh-CN.srt").touch()
            (root / "Drama v2 2024.mkv").touch()
            result = summarize_directories([root])
            keys = [p["pattern"] for p in result["patternsAcrossDirectories"]]
            self.assertIn("drama s01e{episode}.mkv", keys)
            self.assertIn("drama s01e{episode} (1080p).mkv", keys)
            self.assertIn("drama s01e{episode} zh-cn.srt", keys)
            self.assertIn("Drama v2 2024.mkv", result["directories"][0]["exceptions"])

    def test_all_unique_names_have_hard_payload_bound(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for i in range(300):
                (root / f"Totally unique title number {i:04}.longext").touch()
            result = summarize_directories([root], max_entries=300)
            payload = json.dumps(result)
            self.assertLess(len(payload), 900)
            row = result["directories"][0]
            self.assertLessEqual(len(row["exceptions"]), 3)
            self.assertLessEqual(len(result["patternsAcrossDirectories"]), 8)

    def test_entry_and_path_limits(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dirs = []
            for i in range(8):
                d = root / str(i); d.mkdir(); dirs.append(d)
                for j in range(10): (d / f"A E{j:02}.mkv").touch()
            out = summarize_directories(dirs, max_entries=4, max_paths=3)
            self.assertEqual(len(out["directories"]), 3)
            self.assertTrue(out["truncatedDirectories"])
            self.assertTrue(all(d["truncated"] for d in out["directories"]))
            self.assertEqual([Path(d["path"]).name for d in out["directories"]],
                             ["0", "4", "7"])

    def test_overlap_detected_when_shared_by_some_of_three_directories(self):
        with tempfile.TemporaryDirectory() as temp:
            dirs = [Path(temp) / str(i) for i in range(3)]
            for d in dirs:
                d.mkdir()
            (dirs[0] / "Show S01E01.mkv").touch()
            (dirs[1] / "Show S01E01.mkv").touch()
            (dirs[2] / "Show S01E02.mkv").touch()
            result = summarize_directories(dirs)
            pattern = result["patternsAcrossDirectories"][0]
            self.assertEqual(pattern["overlap"], [[1, 1]])

    def test_confirmed_file_sources_and_marked_children(self):
        from safety import encode_tsv, MARKER_FIELDS
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            group = root / "group"; group.mkdir()
            (group / "Episode 01.mkv").touch()
            private = group / "secret.txt"; private.touch()
            markers = [{"path": str(private), "kind": "NO_TOUCH", "by": "test", "note": "", "ts": ""}]
            marker_dir = root / "_organize"; marker_dir.mkdir()
            marker_file = marker_dir / "markers.tsv"
            marker_file.write_bytes(encode_tsv(markers, MARKER_FIELDS))
            from safety import load_markers, block_kind, within
            loaded = load_markers(root)
            permit = lambda p: within(p, root) and not block_kind(p, loaded)
            result = summarize_sources([group, private], permit=permit)
            self.assertEqual(result["directories"][0]["count"], 1)
            self.assertEqual(len(result["directories"]), 1)
            self.assertEqual(result["sampleCompleteness"],
                             "bounded sample; absence does not mean absent from source")

    def test_need_ai_integrates_two_confirmed_directories_in_one_group(self):
        with tempfile.TemporaryDirectory(prefix='.organizer-test-', dir=CORE.parent) as temp:
            base_dir = Path(temp)
            root = base_dir / "root"; root.mkdir()
            node = root / "Library"; node.mkdir()
            first, second = node / "first", node / "second"
            first.mkdir(); second.mkdir()
            for directory, nums in ((first, (1, 2, 5)), (second, (20, 21))):
                for number in nums:
                    (directory / f"Unsorted_S01E{number:02}.mp4").touch()
            probe = root / "probe"; probe.mkdir()
            group = {"name": "unknown series", "units": [str(first), str(second)],
                     "relation": "theme", "confidence": "medium"}
            (probe / "group_library.json").write_text(json.dumps({
                "path": str(node), "groups": [group]}), encoding="utf-8")
            (probe / "units_library.json").write_text(json.dumps({
                "path": str(node), "confirmed_units": [
                    {"path": str(first), "unit_count": 1},
                    {"path": str(second), "unit_count": 1},
                ]}), encoding="utf-8")
            snapshot = root / "decisions.json"
            base = [sys.executable, str(CORE / "decisions.py"), "--root", str(root),
                    "--probe", str(probe), "--out", str(snapshot)]
            env = dict(os.environ, LOCALAPPDATA=str(base_dir / "local"),
                       XDG_STATE_HOME=str(base_dir / "state"), PYTHONIOENCODING="utf-8")

            def run(*args):
                return subprocess.run([*base, *args], env=env, capture_output=True, text=True,
                                      encoding="utf-8", errors="replace")

            result = run("--need-ai")
            self.assertEqual(result.returncode, 1, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(len(data["questions"]), 1)
            question = data["questions"][0]
            summary = data["nameSummary"][question["sampleScope"]]["summary"]
            self.assertEqual([Path(x["path"]).name for x in summary["directories"]],
                             ["first", "second"])
            episode = next(x for x in summary["patternsAcrossDirectories"]
                           if x["pattern"] == "unsorted_s01e{episode}.mp4")
            self.assertEqual(episode["ranges"], [[1, 2], [5, 5], [20, 21]])
            answer = {key: question[key] for key in ("nodeId", "groupId", "observationId")}
            answer.update(category="Media", hypothesis="same series",
                          verification={"method": "read filenames", "findings": "complementary ranges"},
                          confirmation={"holds": True, "confidence": "high", "why": "same identifiers"})
            answers = root / "answers.json"
            answers.write_text(json.dumps({"answers": [answer]}), encoding="utf-8")
            saved = run("--answers", str(answers))
            self.assertEqual(saved.returncode, 0, saved.stderr)
            reused = run("--need-ai")
            self.assertEqual(reused.returncode, 0, reused.stderr)
            self.assertEqual(json.loads(reused.stdout)["questions"], [])
            board = root / 'board.html'
            generated = subprocess.run(
                [sys.executable, str(CORE.parent / "tidy_file_tree.py"), "ui", str(root),
                 "--probe", str(probe), "--decisions", str(snapshot), "--out", str(board)],
                env=env, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(generated.returncode, 0, generated.stderr)
            self.assertIn('"matchedAnswers": 1', board.read_text(encoding="utf-8"))
            (first / "Unsorted_S01E01.mp4").write_bytes(b"changed")
            stale = run("--need-ai")
            self.assertEqual(stale.returncode, 1, stale.stderr)
            self.assertEqual(json.loads(stale.stdout)["questions"][0]["status"], "stale")

    def test_need_ai_uses_only_confirmed_s2_units_and_hides_secrets(self):
        from safety import MARKER_FIELDS, encode_tsv
        with tempfile.TemporaryDirectory(prefix='.organizer-test-', dir=CORE.parent) as temp:
            base_dir = Path(temp)
            root = base_dir / "root"
            node = root / "Library"
            confirmed = node / "confirmed_dir"
            unconfirmed = node / "unconfirmed_dir"
            non_atomic = node / "container_dir"
            secret_dir = node / "secret_vault"
            for folder in (confirmed, unconfirmed, non_atomic, secret_dir):
                folder.mkdir(parents=True)
            for n in (1, 2):
                (confirmed / f"Clip_S01E{n:02}.mp4").touch()
                (unconfirmed / f"Clip_S01E{n + 10:02}.mp4").touch()
                (non_atomic / f"Clip_S01E{n + 20:02}.mp4").touch()
            (secret_dir / "private_token_key.mp4").touch()

            state = root / "_organize"
            probe = state / "probe"
            probe.mkdir(parents=True)
            markers = [{"path": str(secret_dir), "kind": "SECRET", "by": "user", "note": "vault", "ts": "-"}]
            (state / "markers.tsv").write_bytes(encode_tsv(markers, MARKER_FIELDS))
            (probe / "group_library.json").write_text(json.dumps({
                "path": str(node), "groups": [
                    {"name": "mixed batch", "units": [str(confirmed), str(unconfirmed), str(non_atomic)]},
                    {"name": "secret batch", "units": [str(secret_dir)]},
                ]}), encoding="utf-8")
            (probe / "units_library.json").write_text(json.dumps({
                "path": str(node), "confirmed_units": [
                    {"path": str(confirmed), "unit_count": 1},
                    {"path": str(non_atomic), "unit_count": 2},
                    {"path": str(secret_dir), "unit_count": 1},
                ]}), encoding="utf-8")

            env = dict(os.environ, LOCALAPPDATA=str(base_dir / "local"),
                       XDG_STATE_HOME=str(base_dir / "state"), PYTHONIOENCODING="utf-8")
            result = subprocess.run(
                [sys.executable, str(CORE / "decisions.py"), "--root", str(root),
                 "--probe", str(probe), "--need-ai"],
                env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertNotIn("secret_vault", result.stdout + result.stderr)
            self.assertNotIn("private_token_key", result.stdout + result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual([q["group"] for q in data["questions"]], ["mixed batch"])
            summary = data["nameSummary"][data["questions"][0]["sampleScope"]]["summary"]
            self.assertEqual([Path(row["path"]).name for row in summary["directories"]], ["confirmed_dir"])

    def test_need_ai_change_in_second_confirmed_directory_marks_stale(self):
        with tempfile.TemporaryDirectory(prefix='.organizer-test-', dir=CORE.parent) as temp:
            base_dir = Path(temp)
            root = base_dir / "root"
            node = root / "Library"
            part_a, part_b = node / "part_a", node / "part_b"
            part_a.mkdir(parents=True); part_b.mkdir(parents=True)
            for n in (1, 2):
                (part_a / f"Series_S01E{n:02}.mp4").touch()
            for n in (3, 4):
                (part_b / f"Series_S01E{n:02}.mp4").touch()
            probe = root / "probe"; probe.mkdir()
            (probe / "group_library.json").write_text(json.dumps({
                "path": str(node), "groups": [
                    {"name": "cross dir", "units": [str(part_a), str(part_b)]},
                ]}), encoding="utf-8")
            (probe / "units_library.json").write_text(json.dumps({
                "path": str(node), "confirmed_units": [
                    {"path": str(part_a), "unit_count": 1},
                    {"path": str(part_b), "unit_count": 1},
                ]}), encoding="utf-8")
            snapshot = root / "decisions.json"
            base = [sys.executable, str(CORE / "decisions.py"), "--root", str(root),
                    "--probe", str(probe), "--out", str(snapshot)]
            env = dict(os.environ, LOCALAPPDATA=str(base_dir / "local"),
                       XDG_STATE_HOME=str(base_dir / "state"), PYTHONIOENCODING="utf-8")

            first = subprocess.run([*base, "--need-ai"], env=env, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(first.returncode, 1, first.stderr)
            question = json.loads(first.stdout)["questions"][0]
            answer = {k: question[k] for k in ("nodeId", "groupId", "observationId")}
            answer.update(category="Media", hypothesis="same series",
                          verification={"method": "checked names", "findings": "E01-E04"},
                          confirmation={"holds": True, "confidence": "high", "why": "contiguous"})
            answers = base_dir / "answers.json"
            answers.write_text(json.dumps({"answers": [answer]}), encoding="utf-8")
            self.assertEqual(subprocess.run([*base, "--answers", str(answers)], env=env,
                                            capture_output=True, text=True, encoding="utf-8").returncode, 0)
            self.assertEqual(subprocess.run([*base, "--need-ai"], env=env,
                                            capture_output=True, text=True, encoding="utf-8").returncode, 0)

            (part_b / "Series_S01E05.mp4").touch()
            stale = subprocess.run([*base, "--need-ai"], env=env, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(stale.returncode, 1, stale.stderr)
            payload = json.loads(stale.stdout)
            self.assertEqual(payload["questions"][0]["status"], "stale")
            self.assertNotEqual(payload["questions"][0]["observationId"], question["observationId"])
            summary = payload["nameSummary"][payload["questions"][0]["sampleScope"]]["summary"]
            self.assertEqual(summary["patternsAcrossDirectories"][0]["ranges"], [[1, 5]])


if __name__ == "__main__":
    unittest.main()
