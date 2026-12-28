"""End to end browser acceptance for the generated TidyFileTree review board.

Run with: python -m pip install playwright && playwright install chromium
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # Keep the ordinary unit suite dependency-free.
    sync_playwright = None


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "core"))
from ui import group_key


@unittest.skipIf(sync_playwright is None, "install the browser extra: pip install playwright")
class BrowserRegression(unittest.TestCase):
    def test_offline_preview_and_progress_and_project_site(self):
        with tempfile.TemporaryDirectory(prefix=".organizer-test-visual-reports-", dir=PROJECT) as temp:
            base = Path(temp)
            root = base / "root"
            root.mkdir()
            source = root / "sample.txt"
            source.touch()
            actions = base / "actions.tsv"
            actions.write_text(f"op\tsrc\tdst\treason\nrename\t{source}\tfiled.txt\tfixture\n", encoding="utf-8")
            offline = base / "progress.html"
            preview = base / "preview.html"
            env = dict(os.environ, LOCALAPPDATA=str(base / "app-state"),
                       XDG_STATE_HOME=str(base / "state"), PYTHONIOENCODING="utf-8")
            if env.get("TIDY_FILE_TREE_BROWSER_USE_INSTALLED") != "1":
                env["PYTHONPATH"] = str(PROJECT) + os.pathsep + env.get("PYTHONPATH", "")

            def run(*args):
                proc = subprocess.run([sys.executable, "-m", "tidy_file_tree", *map(str, args)],
                                      cwd=base, env=env, capture_output=True, encoding="utf-8")
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            run("progress", root, "--out", offline, "--no-open", "--lang", "en")
            run("apply", root, "--actions", actions, "--dry-run", "--preview-html", preview,
                "--receipt", base / "receipt.json", "--lang", "en")
            self.assertTrue(source.is_file())
            with sync_playwright() as playwright:
                chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
                edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
                executable = next((str(path) for path in (chrome, edge) if path.is_file()), None)
                browser = playwright.chromium.launch(executable_path=executable)
                page = browser.new_page(viewport={"width": 390, "height": 844})
                page.goto(offline.as_uri())
                expect(page.locator("#liveText")).to_have_text("Offline progress snapshot")
                expect(page.locator("#refreshBtn")).to_be_hidden()
                expect(page.locator("#openWorkbench")).to_be_hidden()
                page.locator("#langSelect").select_option("zh-CN")
                expect(page.locator("#liveText")).to_have_text("静态进度快照")

                import progress
                from unittest.mock import patch
                retry_root = base / "retry"
                retry_root.mkdir()
                with patch.dict(os.environ, LOCALAPPDATA=env["LOCALAPPDATA"], XDG_STATE_HOME=env["XDG_STATE_HOME"]):
                    snapshot = progress.collect_snapshot(retry_root)
                snapshot.update(protectedSkipped=2, unverifiedPaths=2,
                                nextStep=dict(id="retry_paths", actor="user", count=2))
                retry = base / "retry.html"
                retry.write_bytes(progress.render_page(dict(lang="en", live=False), snapshot))
                page.goto(retry.as_uri())
                expect(page.locator("#nextStepBanner")).to_contain_text("Skipped 2")
                page.locator("#diagnosticsTitle").click()
                expect(page.locator("#metrics")).to_contain_text("Unverified paths: 2")
                page.locator("#langSelect").select_option("zh-CN")
                expect(page.locator("#nextStepBanner")).to_contain_text("已跳过 2 项")
                expect(page.locator("#metrics")).to_contain_text("其中 2 处路径暂时无法核实")
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

                page.goto(preview.as_uri())
                expect(page.locator("#title")).to_contain_text("Execution preview")
                expect(page.locator("#snapshot")).to_contain_text("no files changed")
                expect(page.locator("#previewNext")).to_contain_text("Check each source")
                expect(page.get_by_text("filed.txt", exact=True).first).to_be_visible()

                page.goto((PROJECT / "site" / "index.html").as_uri())
                expect(page.get_by_role("heading", name="从样本开始")).to_be_visible()
                page.get_by_role('link', name='使用指导').first.click()
                expect(page.get_by_role('heading', name='六步完成一次整理')).to_be_visible()
                page.get_by_role('link', name='开始整理', exact=True).click()
                expect(page.locator('#first code')).to_contain_text('保留安装包')
                page.locator('#first .copy').click()
                expect(page.locator('#first .copy-status')).not_to_be_empty()
                page.locator('#faq summary').last.click()
                expect(page.locator('#faq details[open]')).to_contain_text('0 字节')
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                expect(page.get_by_text('编辑和预演不会移动文件。')).to_be_visible()
                page.get_by_role('link', name='English', exact=True).click()
                expect(page.get_by_role('heading', name='Six steps for one cleanup')).to_be_visible()
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                page.get_by_role('link', name='Back to home').click()
                expect(page.get_by_role('heading', name='Start with a sample')).to_be_visible()
                page.get_by_role('link', name='简体中文', exact=True).click()
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                page.get_by_role("link", name="English", exact=True).click()
                expect(page.get_by_role("link", name="简体中文", exact=True)).to_be_visible()
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                page.get_by_role("link", name="Try the sample").click()
                self.assertTrue(page.url.endswith("#demo"))
                browser.close()

    def test_progress_opens_before_setup_and_updates_its_next_step(self):
        with tempfile.TemporaryDirectory(prefix=".tidy-file-tree-progress-browser-", dir=PROJECT) as temp:
            base = Path(temp)
            root = base / "root"
            inbox = root / "Inbox"
            inbox.mkdir(parents=True)
            env = dict(os.environ, LOCALAPPDATA=str(base / "app-state"),
                       XDG_STATE_HOME=str(base / "state"), PYTHONIOENCODING="utf-8")
            if env.get("TIDY_FILE_TREE_BROWSER_USE_INSTALLED") != "1":
                env["PYTHONPATH"] = str(PROJECT) + os.pathsep + env.get("PYTHONPATH", "")
            command = [sys.executable, "-m", "tidy_file_tree", "progress", str(root), "--no-open", "--lang", "en"]
            with subprocess.Popen(command, cwd=temp, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, encoding="utf-8") as server:
                try:
                    url = server.stdout.readline().strip()
                    self.assertTrue(url.startswith("http://127.0.0.1:"), url)
                    with sync_playwright() as playwright:
                        windows_browsers = [Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
                                            Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")]
                        executable = next((str(path) for path in windows_browsers if path.is_file()), None)
                        browser = playwright.chromium.launch(executable_path=executable)
                        page = browser.new_page()
                        page.goto(url)
                        step = page.locator("#nextStepBanner")
                        expect(step).to_have_attribute("data-step", "start_analysis")
                        expect(step).to_contain_text("No action needed from you now")
                        expect(page.locator("#journey .step")).to_have_count(5)
                        expect(page.locator("#journey")).to_contain_text("Identify files that belong together")
                        page.locator('#quickGuideTitle').click()
                        expect(page.locator('#quickGuide')).to_contain_text('Draft edits, feedback, and previews do not move files')
                        page.locator('#quickGuideTitle').click()
                        expect(page.locator("#journey")).to_contain_text("Decide destinations")
                        expect(page.locator("#stepper")).to_be_hidden()
                        expect(page.locator("#stepper .step")).to_have_count(7)
                        expect(page.locator("#stepper")).to_contain_text("S6")
                        org = root / "_organize"
                        self.assertFalse(org.exists())
                        probe = org / "probe"
                        probe.mkdir(parents=True)
                        (org / "policy.json").write_text(json.dumps({"setup": {"goal": "organize"}}),
                                                         encoding="utf-8")
                        expect(step).to_have_attribute("data-step", "continue_classification")
                        (probe / "probe_inbox.json").write_text(json.dumps({"path": str(inbox), "action": "split"}),
                                                               encoding="utf-8")
                        expect(step).to_have_attribute("data-step", "continue_counting")

                        def run(*args):
                            result = subprocess.run([sys.executable, "-m", "tidy_file_tree", *map(str, args)],
                                                    cwd=base, env=env, capture_output=True, encoding="utf-8")
                            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

                        (probe / "probe_inbox.json").write_text(json.dumps({
                            "path": str(inbox), "action": "rename", "rename_to": "Filed",
                        }), encoding="utf-8")
                        run("ui", root, "--no-open")
                        expect(step).to_have_attribute("data-step", "review_plan")
                        expect(step).to_contain_text("Your action needed")
                        expect(page.locator("#metrics .metric").nth(2).locator(".metric-v")).to_have_text("1")
                        with page.context.expect_page() as popup:
                            page.locator("#openWorkbench").click()
                        board = popup.value
                        expect(board.locator('#choicesButton')).to_be_visible()
                        board.locator('#helpButton').click()
                        expect(board.locator('#helpDialog')).to_be_visible()
                        expect(board.locator('#helpDialog')).to_contain_text('Review the scope first')
                        board.locator('#helpDialog form button').click()
                        board.locator('#changeRequest').click()
                        board.locator('#requestText').fill('Keep this name short')
                        with board.expect_response(lambda r: r.url.endswith('/feedback')) as saved:
                            board.locator('#submitFeedback').click()
                        self.assertEqual(saved.value.status, 200)
                        token = saved.value.json()['id']
                        payload = json.loads((org / 'review' / f'feedback-{token}.json').read_text(encoding='utf-8'))
                        self.assertEqual(payload['text'], 'Keep this name short')
                        preferences = org / 'review' / 'preferences.json'
                        self.assertFalse(preferences.exists())
                        board.get_by_role('button', name='Save separately as a folder preference').click()
                        expect(board.locator('#preferenceNotes')).to_have_value('Keep this name short')
                        self.assertFalse(preferences.exists())
                        with board.expect_response(lambda r: r.url.endswith('/preferences')) as updated:
                            board.locator('#savePreferences').click()
                        self.assertEqual(updated.value.status, 200)
                        self.assertEqual(json.loads(preferences.read_text())['notes'], ['Keep this name short'])
                        board.reload()
                        board.locator('#preferencesButton').click()
                        board.locator('#preferenceNotes').fill('')
                        board.locator('#savePreferences').click()
                        expect(board.locator('#preferencesButton')).to_contain_text('· 0')
                        self.assertEqual(json.loads(preferences.read_text())['notes'], [])
                        self.assertFalse((org / 'workbench-actions.tsv').exists())
                        board.reload()
                        expect(board.locator('#planContent')).to_contain_text('Feedback is pending')
                        board.locator('#planList').click()
                        expect(board.locator('#listRows')).to_contain_text('Change requested')
                        board.keyboard.press('Escape')
                        self.assertEqual(board.evaluate('foState().linked'), 0)
                        board.locator('#detailButton').click()
                        board.get_by_role("button", name="Preview changes").click()
                        expect(board.locator("#reviewStatus")).to_contain_text("Select an item on the left")
                        board.locator('#review form button').click()
                        board.locator('#planButton').click()
                        board.locator('#choicesButton').click()
                        board.get_by_role("button", name="Confirm rename").click()
                        with board.expect_response(lambda response: "/workbench-actions?" in response.url) as reply:
                            board.locator('#planReview').click()
                        self.assertEqual(reply.value.status, 200, f"Origin={reply.value.request.header_value('origin')}")
                        expect(board.locator("#previewNext")).to_contain_text("Check each source")
                        expect(board.locator("#previewBoard")).to_have_text("Back to the review board")
                        board.locator("#language").select_option("zh-CN")
                        expect(board.locator("#previewNext")).to_contain_text("确认执行这份预演")
                        expect(step).to_have_attribute("data-step", "confirm_preview")
                        expect(step.get_by_role("link", name="Open preview")).to_be_visible()
                        actions = org / "workbench-actions.tsv"
                        snapshot = page.request.get(url + "snapshot").json()
                        receipt = Path(snapshot["planReview"]["receipt"])
                        self.assertTrue(actions.is_file())
                        self.assertTrue(receipt.is_file())
                        self.assertFalse((org / "journal.tsv").exists())
                        self.assertTrue(inbox.is_dir())
                        run("apply", root, "--actions", actions, "--receipt", receipt)
                        expect(page.locator("#artSub")).to_contain_text("1 action executed")
                        self.assertEqual(page.request.get(url + snapshot["previewUrl"]).status, 404)
                        self.assertTrue((root / "Filed").is_dir())
                        page.locator('.report-nav a[data-url="history"]').click()
                        expect(page.locator('#title')).to_contain_text("Execution history")
                        expect(page.locator('.report-nav a[aria-current]')).to_have_text("History")
                        page.locator('.report-nav a[data-url="./#folders"]').click()
                        expect(page.locator('#nodesBody')).to_contain_text("Filed")
                        run("undo", "--journal", org / "journal.tsv", "--last")
                        self.assertTrue(inbox.is_dir())
                        browser.close()
                finally:
                    if server.poll() is None:
                        server.terminate()

    def test_feedback_pauses_only_requested_suggestions_in_live_and_offline_boards(self):
        with tempfile.TemporaryDirectory(prefix='.tidy-feedback-', dir=PROJECT) as temp:
            base = Path(temp)
            root = base / 'root'
            probe = root / '_organize' / 'probe'
            probe.mkdir(parents=True)
            env = dict(os.environ, LOCALAPPDATA=str(base / 'local'), XDG_STATE_HOME=str(base / 'state'),
                       PYTHONUTF8='1')
            if env.get('TIDY_FILE_TREE_BROWSER_USE_INSTALLED') != '1':
                env['PYTHONPATH'] = str(PROJECT) + os.pathsep + env.get('PYTHONPATH', '')
            command = [sys.executable, '-B', '-m', 'tidy_file_tree']

            def run(*args):
                result = subprocess.run(command + list(map(str, args)), cwd=base, env=env,
                                        capture_output=True, encoding='utf-8')
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout

            for name in ('Pair-A', 'Pair-B', 'Archive'):
                folder = root / name
                folder.mkdir()
                (probe / f'probe_{name}.json').write_text(json.dumps(
                    dict(path=str(folder), action='whole')), encoding='utf-8')
            packet = json.loads(run('decisions', root, '--round-two', '--fresh'))
            answers = []
            for q in packet['questions']:
                reply = {k: q[k] for k in ('nodeId', 'groupId', 'observationId', 'unitIds')}
                reply.update(mode='keep', hypothesis='checked', verification=dict(method='inspect', findings='ok'),
                             confirmation=dict(holds=True, confidence='high'))
                if q['group'] == 'Pair-A':
                    reply.update(mode='move', target='Archive', planNote='Original recommendation')
                answers.append(reply)
            replies = base / 'answers.json'
            replies.write_text(json.dumps(answers), encoding='utf-8')
            run('decisions', root, '--answers', replies, '--fresh')
            offline = base / 'review.html'
            run('ui', root, '--out', offline, '--no-open', '--lang', 'en')
            with subprocess.Popen(command + ['progress', str(root), '--no-open', '--lang', 'en'],
                                  cwd=base, env=env, stdout=subprocess.PIPE, encoding='utf-8') as server:
                try:
                    url = server.stdout.readline().strip()
                    self.assertTrue(url.startswith('http://127.0.0.1:'), url)
                    with sync_playwright() as p:
                        chrome = Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe')
                        edge = Path(r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe')
                        browser = p.chromium.launch(executable_path=next(
                            (str(x) for x in (chrome, edge) if x.is_file()), None))
                        for live, address in ((True, url + 'workbench'), (False, offline.as_uri())):
                            with self.subTest(live=live):
                                context = browser.new_context()
                                page, other = context.new_page(), context.new_page()
                                page.goto(address)
                                other.goto(address)
                                expect(page.locator('#planAdopt')).to_have_text('Add 3 items to draft')
                                other.locator('#planList').click()
                                other.locator('#listMode').select_option('suggest')

                                def submit(count):
                                    page.locator('#requestText').fill('Please reconsider this')
                                    with (page.expect_response(lambda r: r.url.endswith('/feedback')) if live
                                          else page.expect_download()):
                                        page.locator('#submitFeedback').click()
                                    expect(page.locator('#planContent .feedback-banner')).to_contain_text(
                                        f'groups awaiting an update ({count})')
                                    page.keyboard.press('Escape')

                                page.locator('[data-section]').filter(has_text='Archive').click()
                                page.locator('#editSection').click()
                                scope = page.locator('#feedbackScope')
                                expect(scope.locator(':scope > ul li')).to_have_text(
                                    ['Nodes 1', 'Groups 1', 'Planning units 1', 'Evidence 1'])
                                expect(scope).to_contain_text('ok')
                                expect(scope.locator('.feedback-scope-detail').nth(0)).to_contain_text('Pair-A')
                                expect(scope.locator('.feedback-scope-detail').nth(1)).to_contain_text('Pair-A')
                                page.locator('#requestText').fill('Preserve this text')
                                page.locator('#scopeHelp').click()
                                expect(page.locator('#helpDialog')).to_contain_text('covers its group')
                                expect(page.locator('#helpMode')).to_contain_text('Live drafts' if live else 'Offline drafts')
                                page.keyboard.press('Escape')
                                expect(page.locator('#requestText')).to_have_value('Preserve this text')
                                submit(1)
                                expect(page.locator('.plan-next')).to_contain_text('feedback')
                                expect(page.locator('#planAdopt')).to_have_text('Add 2 items to draft')
                                expect(page.locator('#planContent')).not_to_contain_text('Original recommendation')
                                expect(other.locator('#listRows .simple-row')).to_have_count(2)
                                other.locator('#listSearch').fill('Pair-B')
                                other.locator('[data-edit-row]').click()
                                page.reload()
                                expect(page.locator('#planAdopt')).to_have_text('Add 2 items to draft')
                                page.locator('#planAdopt').click()
                                self.assertEqual(list(page.evaluate('Object.values(foState().placements)')),
                                                 ['@keep', '@keep'])
                                page.locator('#undoButton').click()
                                page.locator('#detailButton').click()
                                page.locator('#groupSearch').fill('Pair-')
                                expect(page.locator('[data-action="apply-suggestion"]')).to_have_count(1)
                                page.locator('#batchVisible').click()
                                self.assertEqual(page.evaluate('foState().linked'), 1)
                                page.locator('#batch').click()
                                self.assertEqual(page.evaluate('foState().linked'), 2)
                                page.locator('#planButton').click()
                                page.locator('#changeRequest').click()
                                scope = page.locator('#feedbackScope')
                                expect(scope.locator(':scope > ul li')).to_have_text(
                                    ['Nodes 3', 'Groups 3', 'Planning units 3', 'Evidence 1'])
                                expect(scope.locator('.feedback-scope-detail').nth(1)).to_contain_text('Pair-A')
                                expect(scope.locator('.feedback-scope-detail').nth(1)).to_contain_text('Pair-B')
                                submit(3)
                                expect(other.locator('#itemLocation')).to_have_text('Unassigned')
                                self.assertEqual(page.evaluate('foState().linked'), 2)
                                page.locator('#undoButton').click()
                                expect(page.locator('#planAdopt')).to_have_count(0)
                                page.locator('#planList').click()
                                page.locator('#listSearch').fill('Pair-A')
                                expect(page.locator('#listRows')).to_contain_text('Change requested')
                                page.locator('[data-edit-row]').click()
                                expect(page.locator('#itemTarget')).to_have_value('')
                                page.locator('#itemTarget').select_option(label='Archive')
                                page.locator('#itemApply').click()
                                self.assertIn(str(root / 'Archive'), page.evaluate('Object.values(foState().placements)'))
                                expect(page.locator('#saveState')).to_be_hidden()
                                if not live:
                                    # A new plan in this tab must not inherit an old whole-plan hold.
                                    for answer in answers:
                                        answer['planNote'] = 'Updated recommendation'
                                    replies.write_text(json.dumps(answers), encoding='utf-8')
                                    run('decisions', root, '--answers', replies, '--fresh')
                                    run('ui', root, '--out', offline, '--no-open', '--lang', 'en')
                                    page.reload()
                                    expect(page.locator('#planAdopt')).to_be_visible()
                                    expect(page.locator('#planContent .feedback-banner')).to_have_count(0)
                                    page.evaluate("""() => {
                                        const write = Storage.prototype.setItem;
                                        Storage.prototype.setItem = function(k,v) {
                                            if (this === sessionStorage) throw new DOMException('Full','QuotaExceededError');
                                            return write.call(this,k,v);
                                        };
                                    }""")
                                    page.locator('#changeRequest').click()
                                    submit(3)
                                    expect(page.locator('#planAdopt')).to_have_count(0)
                                    expect(page.locator('#planContent')).to_contain_text('could not save the feedback scope')
                                context.close()
                        browser.close()
                finally:
                    server.terminate()
            self.assertTrue((root / 'Pair-A').is_dir())
            self.assertFalse((root / '_organize' / 'workbench-actions.tsv').exists())

    def test_large_space_review_paginates_and_keeps_unmeasured_items_distinct(self):
        from ui import render_html
        with tempfile.TemporaryDirectory(prefix='.tidy-space-demo-', dir=PROJECT) as temp:
            root = Path(temp)
            groups = []
            for i in range(701):
                name = f'File-{i:03}'
                groups.append(dict(id=str(i), name=name, status='verified', batchEligible=True,
                    units=[dict(id=i, relative=name, source=str(root / name), sourceWitness=str(i))],
                    suggest=dict(target='@keep'), sizeBytes=i * 1024 if i else None, sizePartial=i==700,
                    ai=dict(spaceAdvice=dict(kind='project', note='Check build settings')) if i==700 else None))
            data = dict(root=str(root), spaceGoal=True, sizeReport=True, zones=[], proposedCategories={},
                        nodes=[dict(id='files', name='files', path=str(root), groups=groups)])
            board = root / 'plan.html'
            board.write_text(render_html(root, data, lang='en'), encoding='utf-8')
            with sync_playwright() as p:
                chrome = Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe')
                edge = Path(r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe')
                browser = p.chromium.launch(executable_path=next((str(x) for x in (chrome, edge) if x.is_file()), None))
                page = browser.new_page(viewport=dict(width=360,height=800), color_scheme='dark')
                page.goto(board.as_uri())
                expect(page.locator('.space-line')).to_have_count(3)
                expect(page.locator('.space-line').first).to_contain_text('≥ 700 KiB')
                expect(page.locator('.space-line').first).to_contain_text('Check build settings')
                expect(page.locator('.space-card')).to_contain_text('0 bytes')
                page.locator('#spaceAdvice').click()
                expect(page.locator('#pageRows .locate')).to_have_count(1)
                page.keyboard.press('Escape')
                page.locator('#planList').click()
                expect(page.locator('.simple-row')).to_have_count(16)
                page.locator('#listRows [data-page="1"]').click()
                expect(page.locator('.simple-row').first).to_contain_text('File-016')
                page.locator('#listSearch').fill('File-700')
                expect(page.locator('.simple-row')).to_have_count(1)
                page.locator('#overview .dialog-head button').click()
                page.locator('#planSizes').click()
                page.locator('#rowFilter').fill('File-000')
                expect(page.locator('#pageRows .locate')).to_contain_text('Unknown size')
                page.locator('#overview .dialog-head button').click()
                page.locator('#planAdopt').click()
                expect(page.locator('#planReview')).to_be_hidden()
                self.assertEqual(page.evaluate('foState().linked'), 701)
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), 360)
                browser.close()

    def test_verified_draft_review_across_folders_and_mobile(self):
        with tempfile.TemporaryDirectory(prefix='.tidy-file-tree-review-', dir=PROJECT) as tmp:
            base = Path(tmp)
            root = base / 'root'
            probe = root / '_organize' / 'probe'
            probe.mkdir(parents=True)
            env = dict(os.environ, LOCALAPPDATA=str(base / 'local'), XDG_STATE_HOME=str(base / 'state'),
                       PYTHONUTF8='1')
            if env.get('TIDY_FILE_TREE_BROWSER_USE_INSTALLED') != '1':
                env['PYTHONPATH'] = str(PROJECT) + os.pathsep + env.get('PYTHONPATH', '')

            def run(*args):
                proc = subprocess.run([sys.executable, '-m', 'tidy_file_tree', *map(str, args)],
                                      cwd=base, env=env, capture_output=True, encoding='utf-8')
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                return proc.stdout

            def stage(prefix, node, **fields):
                (probe / f'{prefix}_{node.name}.json').write_text(
                    json.dumps(dict(path=str(node), **fields)), encoding='utf-8')

            for name in ['Left', 'Right', 'Archive', 'Other']:
                folder = root / name
                folder.mkdir()
                if name == 'Archive':
                    stage('probe', folder, action='enter', enter_children=[])
                elif name == 'Other':
                    (folder / 'other.txt').write_bytes(b'x' * 4096)
                    stage('probe', folder, action='whole')
                else:
                    (folder / 'notes.pdf').touch()
                    stage('probe', folder, action='split')
                    stage('units', folder, schema=2, total_units=1, confirmed_units=[
                        dict(path='notes.pdf', type='lesson', verified_by='inspected ' + name)])
            stage('group', root / 'Left', groups=[dict(name='Both', units=[
                'notes.pdf', str(root / 'Right' / 'notes.pdf')])])
            for name in ('LoRA', 'AI 模型'):
                (root / name).mkdir()
                stage('probe', root / name, action='whole')
            packet = json.loads(run('decisions', root, '--round-two', '--fresh'))
            answers = []
            for q in packet['questions']:
                answer = {k: q[k] for k in ('nodeId', 'groupId', 'observationId', 'unitIds')}
                answer.update(mode='move', target='Archive', hypothesis='checked',
                              planNote='Store lessons together', example=q['group'] == 'Both',
                              verification=dict(method='inspect', findings='confirmed'),
                              confirmation=dict(holds=True, confidence='high'))
                answers.append(answer)
            answer_file = base / 'answers.json'
            choices = [q['reviewId'] for q in packet['userDecisions']]
            answer_file.write_text(json.dumps(dict(answers=answers, reviewQuestions=[
                dict(question='Keep both model folders?', reviewIds=choices, options=[
                    dict(label='Keep', preview=['AI/LoRA', 'AI/Models'], recommended=True),
                    dict(label='Arrange', preview=['Archive/Models'])])])), encoding='utf-8')
            run('decisions', root, '--answers', answer_file, '--fresh')
            board = base / 'board.html'
            run('decisions', root, '--answers', answer_file, '--fresh')
            run('ui', root, '--out', board, '--lang', 'en', '--no-open', '--size')
            with sync_playwright() as playwright:
                chrome = Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe')
                edge = Path(r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe')
                browser = playwright.chromium.launch(executable_path=next(
                    (str(path) for path in (chrome, edge) if path.is_file()), None))
                page = browser.new_page(viewport=dict(width=390, height=844))
                errors = []
                page.on('pageerror', lambda exc: errors.append(str(exc)))
                page.goto(board.as_uri())
                self.assertEqual(page.evaluate('document.documentElement.scrollWidth'), 390)
                expect(page.locator('#planContent')).to_contain_text('Store lessons together')
                expect(page.locator('#planAdopt')).to_have_text('Add 3 items to draft')
                self.assertLess(page.locator('#planAdopt').bounding_box()['y'], 790)
                page.locator('#planList').click()
                expect(page.locator('#listRows .simple-row')).to_have_count(5)
                page.locator('#listMode').select_option('suggest')
                expect(page.locator('#listRows .simple-row')).to_have_count(3)
                page.locator('#listSearch').fill('Left/')
                expect(page.locator('#listRows .simple-row')).to_have_count(1)
                page.locator('[data-edit-row]').click()
                page.get_by_text('Ask AI to reconsider this group', exact=True).click()
                expect(page.locator('#feedbackScope')).to_contain_text('Planning units 2')
                expect(page.locator('#feedbackScope')).not_to_contain_text('Other')
                self.assertTrue(page.locator('#overviewBody').evaluate('el => el.scrollWidth <= el.clientWidth'))
                page.locator('#itemTarget').select_option('@new')
                page.locator('#itemNew').fill('../Outside')
                page.locator('#itemApply').click()
                expect(page.locator('#itemError')).not_to_be_empty()
                page.locator('#itemNew').fill('Reading/Notes')
                page.locator('#itemApply').click()
                expect(page.locator('#listNotice')).to_contain_text('Draft updated')
                self.assertEqual(list(page.evaluate('Object.values(foState().placements)')),
                                 [str(root / 'Reading' / 'Notes')])
                self.assertFalse((root / 'Reading').exists())
                page.locator('#listMode').select_option('draft')
                page.locator('[data-edit-row]').click()
                page.locator('#itemKeep').click()
                self.assertEqual(list(page.evaluate('Object.values(foState().placements)')), ['@keep'])
                page.keyboard.press('Escape')
                page.locator('#undoButton').click()
                page.locator('#undoButton').click()
                self.assertEqual(page.evaluate('foState().linked'), 0)
                page.locator('#choicesButton').click()
                page.locator('#deferChoice').click()
                expect(page.locator('#overview')).to_be_hidden()
                expect(page.locator('#choicesButton')).to_be_visible()
                page.locator('#planSizes').click()
                expect(page.locator('#pageRows .locate').first).to_contain_text('4 KiB · Other')
                page.locator('#rowFilter').fill('Both')
                expect(page.locator('#pageRows .locate')).to_have_count(1)
                page.locator('#overview .dialog-head button').click()
                page.locator('#planChanges').click()
                expect(page.locator('#overviewBody')).to_contain_text('Destination or status changed 0')
                page.keyboard.press('Escape')
                page.locator('[data-section]').first.click()
                page.locator('#editStructure').click()
                page.locator('#branchDest').fill('../Outside')
                expect(page.locator('#branchApply')).to_be_disabled()
                page.locator('#branchDest').fill('Library/Notes')
                expect(page.locator('#branchPreview')).to_contain_text('updates 3 items')
                page.locator('#branchApply').click()
                self.assertFalse((root / 'Library').exists())
                self.assertEqual(set(page.evaluate('Object.values(foState().placements)')), {str(root / 'Library' / 'Notes')})
                page.locator('[data-section]').first.click()
                page.locator('#editStructure').click()
                page.locator('#branchDest').fill('Archive')
                page.locator('#flatten').check()
                page.locator('#branchApply').click()
                self.assertEqual(set(page.evaluate('Object.values(foState().placements)')), {str(root / 'Archive')})
                page.locator('#undoButton').click()
                page.locator('#undoButton').click()
                self.assertEqual(page.evaluate('foState().linked'), 0)
                page.locator('#planSample').click()
                page.locator('[data-sample-feedback]').first.click()
                expect(page.locator('#feedbackScope')).to_contain_text('Groups 1')
                page.keyboard.press('Escape')
                page.locator('#planSample').click()
                page.locator('[data-sample-target]').first.select_option('@keep')
                page.locator('[data-sample-apply]').first.click()
                self.assertEqual(page.evaluate('foState().linked'), 1)
                page.locator('#undoButton').click()
                expect(page.locator('article.card')).to_have_count(0)
                expect(page.locator('#planReview')).to_be_disabled()
                page.locator('#choicesButton').click()
                expect(page.locator('#overviewBody')).to_contain_text('Keep both model folders?')
                expect(page.locator('.strategy')).to_have_count(2)
                expect(page.locator('.strategy pre').first).to_contain_text('├─ LoRA')
                page.locator('.strategy').last.click()
                page.locator('#requestText').fill('Review installation paths')
                with page.expect_download() as download:
                    page.locator('#submitFeedback').click()
                feedback = base / 'feedback.json'
                download.value.save_as(feedback)
                result = json.loads(run('decisions', root, '--feedback', feedback))
                self.assertEqual(result['feedback']['selectedOption']['label'], 'Arrange')
                self.assertEqual(result['feedback']['text'], 'Review installation paths')
                self.assertFalse(result['questions'])
                self.assertEqual(len(result['userDecisions']), 2)
                self.assertEqual(page.evaluate('window.foState().linked'), 0)
                page.locator('#overview details').filter(has=page.locator('#choiceKeep')).locator('summary').click()
                page.locator('#choiceKeep').click()
                self.assertEqual(page.evaluate('window.foState().linked'), 2)
                expect(page.locator('#choicesButton')).to_have_count(0)
                page.locator('#undoButton').click()
                expect(page.locator('#choicesButton')).to_be_visible()
                page.locator('[data-section]').first.click()
                expect(page.locator('#overviewBody')).to_contain_text('Examples selected by AI')
                page.locator('#sectionRows').click()
                page.locator('#rowFilter').fill('Right/')
                expect(page.locator('#pageRows .locate')).to_have_count(1)
                page.locator('#pageRows .locate').click()
                expect(page.locator('article.focused')).to_contain_text('Both')
                page.locator('#planButton').click()
                page.locator('#planAdopt').click()
                self.assertEqual(page.evaluate('window.foState().linked'), 3)
                page.locator('#undoButton').click()
                page.locator('#detailButton').click()
                page.locator('#groupSearch').fill('Both')
                expect(page.locator('article details')).to_have_attribute('open', '')
                expect(page.locator('article')).to_contain_text('inspected Right')
                expect(page.locator('article')).to_contain_text('Right/notes.pdf')
                page.locator('#batchVisible').click()
                self.assertEqual(page.evaluate('window.foState().linked'), 2)
                page.locator('#undoButton').click()
                page.locator('#batch').click()
                expect(page.locator('#reviewButton')).to_contain_text('(3)')
                page.locator('#compare').click()
                expect(page.locator('#overview')).to_contain_text('Duplicate names')
                expect(page.locator('.trees section').last.locator('li b')).to_have_count(3)
                page.keyboard.press('Escape')
                page.locator('#undoButton').click()
                expect(page.locator('#batch')).to_contain_text('(2)')
                page.locator('#redoButton').click()
                expect(page.locator('#batch')).to_be_hidden()
                page.locator('#undoButton').click()
                page.locator('.unit .port').first.click()
                expect(page.locator('#backToCards')).to_be_visible()
                page.locator('[data-target="@keep"] .target-port').click()
                expect(page.locator('#batch')).to_contain_text('(1)')
                page.locator('#batch').click()
                expect(page.locator('#reviewButton')).to_contain_text('(1)')
                page.locator('#byTarget').click()
                expect(page.locator('#overview')).to_contain_text('Keep in place')
                page.locator('.locate').filter(has_text='Left/notes.pdf').click()
                expect(page.locator('article.focused')).to_contain_text('Both')
                # Simulate localStorage reaching quota. Large drafts must still
                # round-trip through IndexedDB with the original witnesses.
                page.evaluate("""() => {
                    const write = Storage.prototype.setItem;
                    Storage.prototype.setItem = function(k,v) {
                        if (k.startsWith('tidy-file-tree-wires-') && v.startsWith('['))
                            throw new DOMException('Full', 'QuotaExceededError');
                        return write.call(this,k,v);
                    };
                }""")
                page.locator('#planButton').click()
                page.locator('#choicesButton').click()
                page.locator('#overview details').filter(has=page.locator('#choiceTarget')).locator('summary').click()
                page.locator('#choiceTarget').select_option(label='Archive')
                page.locator('#choiceApply').click()
                expect(page.locator('#saveState')).to_be_hidden()
                self.assertEqual(page.evaluate('foState().linked'), 4)
                page.reload()
                expect(page.locator('#planReview')).to_be_enabled()
                self.assertEqual(page.evaluate('foState().linked'), 4)
                expect(page.locator('#choicesButton')).to_have_count(0)
                self.assertFalse(errors)
                browser.close()
            self.assertTrue((root / 'Left' / 'notes.pdf').is_file())
            self.assertEqual(list((root / 'Archive').iterdir()), [])
            self.assertFalse((root / '_organize' / 'journal.tsv').exists())

    def test_explicit_rename_exports_previews_executes_and_undoes(self):
        with tempfile.TemporaryDirectory(prefix='.tidy-file-tree-browser-rename-', dir=PROJECT) as tmp:
            base = Path(tmp)
            root = base / 'root'
            source = root / 'New folder'
            source.mkdir(parents=True)
            (source / 'sample.txt').touch()
            state = root / '_organize'
            probe = state / 'probe'
            probe.mkdir(parents=True)
            (probe / 'probe_rename.json').write_text(json.dumps({
                'path': str(source), 'action': 'rename', 'rename_to': 'Meeting Notes',
            }), encoding='utf-8')
            env = dict(os.environ, LOCALAPPDATA=str(base / 'local'), PYTHONIOENCODING='utf-8')
            if not os.environ.get('TIDY_FILE_TREE_BROWSER_USE_INSTALLED'):
                env['PYTHONPATH'] = str(PROJECT) + os.pathsep + env.get('PYTHONPATH', '')

            def run(*args):
                result = subprocess.run([sys.executable, '-m', 'tidy_file_tree', *map(str, args)],
                                        cwd=base, env=env, capture_output=True, encoding='utf-8')
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

            board = base / 'board.html'
            run('ui', root, '--out', board, '--lang', 'en')
            actions = base / 'actions.tsv'
            with sync_playwright() as p:
                chrome = Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe')
                edge = Path(r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe')
                executable = chrome if chrome.is_file() else edge if edge.is_file() else None
                browser = p.chromium.launch(executable_path=str(executable) if executable else None)
                page = browser.new_page(accept_downloads=True)
                page.set_default_timeout(5000)
                page.goto(board.as_uri())
                page.locator('#detailButton').click()
                self.assertTrue(page.get_by_text('Suggested rename: New folder → Meeting Notes').is_visible())
                self.assertEqual(page.evaluate('window.foState().linked'), 0)
                page.get_by_role('button', name='Confirm rename').click()
                page.locator('#undoButton').click()
                self.assertEqual(page.evaluate('window.foState().linked'), 0)
                page.locator('#redoButton').click()
                page.reload()
                page.locator('#detailButton').click()
                self.assertEqual(page.evaluate('window.foState().linked'), 1)
                page.locator('#reviewButton').click()
                expect(page.locator('#reviewPaths')).to_contain_text('Rename')
                page.locator('#reviewList summary').click()
                self.assertIn('Scheduled to rename (1)', page.locator('#reviewText').inner_text())
                with page.expect_download() as download:
                    page.locator('#downloadActions').click()
                download.value.save_as(actions)
                browser.close()

            [header, action] = actions.read_text(encoding='utf-8').splitlines()
            self.assertEqual(header, 'op\tsrc\tdst\treason')
            self.assertEqual(action.split('\t')[:3], ['rename', str(source), 'Meeting Notes'])
            receipt = base / 'receipt.json'
            run('apply', root, '--actions', actions, '--receipt', receipt, '--dry-run')
            self.assertTrue(source.is_dir())
            run('apply', root, '--actions', actions, '--receipt', receipt)
            self.assertTrue((root / 'Meeting Notes' / 'sample.txt').is_file())
            run('undo', '--journal', state / 'journal.tsv', '--last')
            self.assertTrue((source / 'sample.txt').is_file())

    def test_scan_drafts_export_ai_questions_and_import_only_current_answers(self):
        with tempfile.TemporaryDirectory(prefix=".tidy-file-tree-browser-ai-", dir=PROJECT) as temp:
            root = Path(temp) / "library"
            for title, season_episodes in (("Sky", (1, 1)), ("Morning", (1, 2))):
                for index, episode in enumerate(season_episodes):
                    batch = root / title / f"fixture-batch-{index}"
                    batch.mkdir(parents=True)
                    (batch / f"{title}.S01E{episode:02}.mkv").touch()
            before = sorted(root.rglob("*"))
            env = os.environ.copy()
            if env.get("TIDY_FILE_TREE_BROWSER_USE_INSTALLED") != "1":
                env["PYTHONPATH"] = str(PROJECT) + os.pathsep + env.get("PYTHONPATH", "")
            env["LOCALAPPDATA"] = str(Path(temp) / "appdata")
            env["XDG_STATE_HOME"] = str(Path(temp) / "state")
            command = [sys.executable, "-m", "tidy_file_tree", "scan", str(root), "--tree", "--no-open", "--lang", "en"]
            with subprocess.Popen(command, cwd=temp, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace") as server:
                try:
                    url = server.stdout.readline().strip()
                    self.assertTrue(url.startswith("http://127.0.0.1:"), url)
                    with sync_playwright() as p:
                        chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
                        edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
                        executable = chrome if chrome.is_file() else edge if edge.is_file() else None
                        browser = p.chromium.launch(executable_path=str(executable) if executable else None)
                        page = browser.new_page(accept_downloads=True)
                        page.set_default_timeout(5000)
                        page.goto(url)
                        page.locator("#ai-export").wait_for()
                        with page.expect_download() as draft_file:
                            page.locator("#draft-download").click()
                        draft = json.loads(draft_file.value.path().read_text(encoding="utf-8"))
                        self.assertEqual(draft["root"], ".")
                        self.assertNotIn(str(root).replace("\\", "/"),
                                         json.dumps(draft).replace("\\\\", "/"))
                        rows = [row for group in draft["groups"] for row in group["rows"]]
                        self.assertTrue(rows)
                        self.assertTrue(all(not Path(row["source"]).is_absolute() for row in rows))
                        self.assertTrue(all(not Path(row["target"]).is_absolute() for row in rows if row["target"]))
                        with page.expect_download() as download:
                            page.locator("#ai-export").click()
                        questions = json.loads(download.value.path().read_text(encoding="utf-8"))
                        [question] = questions["questions"]
                        self.assertEqual(question["title"], "Sky")
                        self.assertNotIn("fixture-batch-", json.dumps(questions))
                        answer = {
                            "id": question["id"], "hypothesis": "These may be different editions.",
                            "verification": {"method": "Compare names", "findings": "Two candidates for episode 1"},
                            "confirmation": {"recommendation": "needs_more_evidence", "confidence": "medium",
                                             "why": "The episode numbers overlap.", "residualRisk": "Edition is unknown."},
                        }
                        staged_answers = Path(temp) / "answers.json"
                        duplicate = {**answer, "id": "duplicate-id"}
                        staged_answers.write_text(json.dumps({
                            "format": questions["answerFormat"]["format"],
                            "answers": [answer, {**answer, "id": "unmatched-id"}, duplicate, duplicate],
                        }), encoding="utf-8")
                        page.locator("#draft-node").select_option(label="Morning")
                        page.locator("#ai-file").set_input_files(str(staged_answers))
                        notice = page.locator("#ai-message")
                        expect(notice).to_have_text("Imported 1 · invalid or duplicate 2 · unmatched to this scan 1")
                        self.assertEqual(page.locator("#draft-node option:checked").inner_text(), "Sky")
                        self.assertIn("Needs review", page.locator("#drafts details summary").inner_text())
                        self.assertIn(answer["verification"]["findings"], page.locator(".ai-review").inner_text())
                        page.locator("#rescan").click()
                        expect(page.locator("#ai-count")).to_have_text("AI review · 1 of 1 answered")

                        source = root / "Sky/fixture-batch-0/Sky.S01E01.mkv"
                        changed = source.with_name("Sky.S01E01.alt.mkv")
                        source.rename(changed)
                        try:
                            page.locator("#rescan").click()
                            expect(page.locator("#ai-count")).to_have_text("AI review · 0 of 1 answered")
                            page.locator("#ai-file").set_input_files(str(staged_answers))
                            expect(notice).to_have_text("Imported 0 · invalid or duplicate 2 · unmatched to this scan 2")
                        finally:
                            changed.rename(source)
                        browser.close()
                finally:
                    if server.poll() is None:
                        server.terminate()
            self.assertEqual(sorted(root.rglob("*")), before)

    def test_scan_tree_pagination_rescan_state_and_retry(self):
        with tempfile.TemporaryDirectory(prefix=".tidy-file-tree-browser-page-", dir=PROJECT) as temp:
            base = Path(temp)
            root = base / "library"
            root.mkdir()
            for index in range(260):
                (root / f"sub_{index:03}").mkdir()
            (root / "sub_000" / "Inner").mkdir()
            (root / "sub_150" / "file.bin").write_bytes(b"x" * 2048)
            secret = root / "SECRET_UI_TEST"
            secret.mkdir()
            state = root / "_organize"
            state.mkdir()
            (state / "markers.tsv").write_text(
                f"path\tkind\tby\tnote\tts\n{secret}\tSECRET\tfixture\t\t\n",
                encoding="utf-8",
            )
            env = dict(os.environ, LOCALAPPDATA=str(base / "appdata"),
                       XDG_STATE_HOME=str(base / "state"), PYTHONIOENCODING="utf-8")
            if env.get("TIDY_FILE_TREE_BROWSER_USE_INSTALLED") != "1":
                env["PYTHONPATH"] = str(PROJECT) + os.pathsep + env.get("PYTHONPATH", "")
            command = [sys.executable, "-m", "tidy_file_tree", "scan", str(root),
                       "--tree", "--depth", "1", "--no-open", "--lang", "en"]
            with subprocess.Popen(command, cwd=temp, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace") as server:
                try:
                    url = server.stdout.readline().strip()
                    self.assertTrue(url.startswith("http://127.0.0.1:"), url)
                    with sync_playwright() as p:
                        chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
                        edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
                        executable = chrome if chrome.is_file() else edge if edge.is_file() else None
                        browser = p.chromium.launch(executable_path=str(executable) if executable else None)
                        page = browser.new_page()
                        page.set_default_timeout(7000)
                        page.goto(url)
                        load_more = page.locator('[data-load-more="0"]')
                        expect(load_more).to_have_text("Load next batch of subfolders (+21)")
                        self.assertNotIn("SECRET_UI_TEST", page.content())

                        expect(page.locator('[data-id="0"] [data-size]')).to_contain_text('2 KiB')
                        page.locator('#size-order').click()
                        expect(page.locator('#tree .node-title').nth(1)).to_have_text('sub_150')
                        page.locator('#size-order').click()
                        expect(page.locator('#tree .node-title').nth(1)).to_have_text('sub_000')

                        expect(page.locator('body')).to_have_attribute('data-view', 'list')
                        page.locator('button[data-view="space"]').click()
                        expect(page.locator('#tree .node-title').nth(1)).to_have_text('sub_150')
                        expect(page.locator('#scan-help')).to_contain_text('Parent totals')
                        self.assertEqual(page.locator('#tree .node').nth(1).evaluate(
                            "e=>e.style.getPropertyValue('--share')"), '100%')
                        page.locator('button[data-view="tree"]').click()
                        expect(page.locator('#canvas-zoom')).to_be_visible()
                        page.locator('button[data-view="list"]').click()
                        expect(page.locator('#tree .node-title').nth(1)).to_have_text('sub_000')
                        page.set_viewport_size(dict(width=390, height=844))
                        page.locator('#tree-search').fill('not-a-folder')
                        expect(page.locator('#no-matches')).to_be_visible()
                        self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), 390)
                        page.locator('#tree-search').fill('')
                        page.set_viewport_size(dict(width=1280, height=720))

                        # Transient failure shows error + retry in both English and Chinese.
                        def fail_expand(route):
                            route.fulfill(status=500, content_type="application/json",
                                          body='{"error":"temporary failure"}')

                        page.route("**/expand?*", fail_expand)
                        load_more.click()
                        expect(load_more).to_have_text("Load failed · Retry")
                        expect(page.locator("#details")).to_contain_text("Could not expand folder: temporary failure")
                        page.locator("#lang-select").select_option("zh-CN")
                        expect(load_more).to_have_text("加载失败，点击重试")
                        page.locator("#lang-select").select_option("en")
                        page.unroute("**/expand?*", fail_expand)

                        # Retry loads the remaining 21 items with no duplicates.
                        load_more.click()
                        expect(load_more).to_be_hidden()
                        expect(page.locator("#details")).to_contain_text("260")
                        self.assertEqual(page.locator('#tree button[data-id]').count(), 261)
                        self.assertNotIn("SECRET_UI_TEST", page.content())

                        # Preserve selection across rescan and discard stale in-flight expand responses.
                        page.locator('#tree button[data-id]').filter(has_text="sub_000").first.click()
                        expect(page.locator("#details h2")).to_have_text("sub_000")
                        page.evaluate("""() => {
                            const orig = window.fetch.bind(window);
                            window.__resolveStaleExpand = null;
                            window.fetch = (input, init) => {
                                const target = typeof input === 'string' ? input : String(input?.url || '');
                                if (target.includes('expand?') && target.includes('sub_000')) {
                                    return new Promise(resolve => {
                                        window.__resolveStaleExpand = () => resolve(new Response(JSON.stringify({
                                            children: [{name: 'STALE_GHOST_DIR', status: 'judged', kind: 'empty', basis: 'empty',
                                                        files: 0, folders: 0, excluded: 0, limited: false, hasMore: false, unloaded: 0}],
                                            limited: false, hasMore: false, remaining: 0, nextCursor: null, nextOffset: null, scanLimited: false
                                        }), {status: 200, headers: {'Content-Type': 'application/json'}}));
                                    });
                                }
                                return orig(input, init);
                            };
                        }""")
                        page.locator('#details button[data-drill-node]').click()
                        page.wait_for_function("() => typeof window.__resolveStaleExpand === 'function'")
                        page.locator("#rescan").click()
                        expect(page.locator("#summary")).to_contain_text("Scan complete")
                        expect(page.locator("#details h2")).to_have_text("sub_000")
                        page.evaluate("""async () => {
                            window.__resolveStaleExpand();
                            await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                        }""")
                        self.assertNotIn("STALE_GHOST_DIR", page.content())
                        browser.close()
                finally:
                    if server.poll() is None:
                        server.terminate()

    def test_history_filters_late_arrivals_and_browses_large_live_folders(self):
        with tempfile.TemporaryDirectory(prefix=".tidy-file-tree-history-browser-", dir=PROJECT) as temp:
            base = Path(temp)
            root = base / "root"
            old = root / "Intake" / "Toolkit"
            old.mkdir(parents=True)
            (old / "original.txt").touch()
            incoming = root / "incoming.txt"
            incoming.touch()
            archive = root / "Archive"
            archive.mkdir()
            crowded = root / "Crowded"
            crowded.mkdir()
            for i in range(520):
                (crowded / f"{i:03}.txt").touch()
            env = dict(os.environ, LOCALAPPDATA=str(base / "app-state"),
                       XDG_STATE_HOME=str(base / "state"), PYTHONIOENCODING="utf-8")
            if env.get("TIDY_FILE_TREE_BROWSER_USE_INSTALLED") != "1":
                env["PYTHONPATH"] = str(PROJECT) + os.pathsep + env.get("PYTHONPATH", "")
            cli = [sys.executable, "-m", "tidy_file_tree"]
            actions = base / "actions.tsv"
            for operation, source, target in (
                ("mkdir", "-", old / "NewFolder"),
                ("move", old, archive),
                ("move", incoming, archive / old.name),
            ):
                actions.write_text(f"op\tsrc\tdst\treason\n{operation}\t{source}\t{target}\tfixture\n",
                                   encoding="utf-8")
                result = subprocess.run(cli + ["apply", str(root), "--actions", str(actions)],
                                        cwd=base, env=env, capture_output=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

            report = base / "history.html"
            result = subprocess.run(cli + ["history", str(root), "--out", str(report), "--lang", "en"],
                                    cwd=base, env=env, capture_output=True, encoding="utf-8")
            self.assertEqual(result.returncode, 0, result.stderr)
            with sync_playwright() as playwright:
                chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
                edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
                executable = next((str(path) for path in (chrome, edge) if path.is_file()), None)
                browser = playwright.chromium.launch(executable_path=executable)
                page = browser.new_page()
                page.add_init_script("""
                    Object.defineProperty(navigator, 'clipboard', {value: {
                      writeText: async (text) => { window.copiedUndo = text; }
                    }});
                """)
                page.set_default_timeout(7000)
                page.goto(report.as_uri())
                page.locator('#expTree button[data-exp-dir="Intake"]').click()
                page.locator("#expListPane tr").filter(has_text="Toolkit").dblclick()
                expect(page.locator("#expListPane .exp-item-name")).to_have_text(["original.txt"])
                page.get_by_role("button", name="Copy undo preview command for parent action").click()
                expect(page.locator("[data-exp-undo-seq]")).to_have_text("Copied")
                self.assertIn(" --exact-seq ", page.evaluate("window.copiedUndo"))
                self.assertTrue(page.evaluate("window.copiedUndo").endswith(" --dry-run"))
                page.locator("#expHome").click()
                page.locator("#expListPane tr").filter(has_text="Crowded").dblclick()
                expect(page.locator("#expBanner")).to_contain_text("contains only part of this folder")

                command = cli + ["history", str(root), "--serve", "--no-open", "--lang", "en"]
                with subprocess.Popen(command, cwd=base, env=env, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, text=True, encoding="utf-8") as server:
                    try:
                        url = server.stdout.readline().strip()
                        self.assertTrue(url.startswith("http://127.0.0.1:"), url)
                        checks = []

                        def deny_status(route):
                            checks.append(route.request.url)
                            route.fulfill(status=503, content_type="application/json", body='{"ok":false}')

                        page.route("**/stat?*", deny_status)
                        page.goto(url)
                        retry = page.get_by_role("button", name="Could not check current status · Retry")
                        expect(retry).to_be_visible()
                        page.locator("#expOnlyChanged").check()
                        page.locator("#expOnlyChanged").uncheck()
                        expect(retry).to_be_visible()
                        initial_path = checks[0]
                        self.assertEqual(checks.count(initial_path), 1)
                        retry.click()
                        expect(retry).to_be_visible()
                        self.assertEqual(checks.count(initial_path), 2)
                        page.locator('#expTree button[data-exp-dir="Intake"]').click()
                        page.locator("#expListPane tr").filter(has_text="Toolkit").dblclick()
                        expect(page.locator("#expListPane .exp-item-name")).to_have_text(["original.txt"])
                        page.locator("#expHome").click()
                        page.locator("#expListPane tr").filter(has_text="Crowded").dblclick()
                        more = page.get_by_role("button", name="Load more entries")
                        expect(more).to_be_visible()
                        for _ in range(10):
                            if page.locator("#expListPane tbody tr").count() == 520:
                                break
                            more.click()
                            expect(page.get_by_text("Loading folder contents…")).to_have_count(0)
                        expect(page.locator("#expListPane tbody tr")).to_have_count(520)
                    finally:
                        if server.poll() is None:
                            server.terminate()
                browser.close()

    def test_review_board_to_receipted_apply_and_undo(self):
        with tempfile.TemporaryDirectory(prefix=".tidy-file-tree-browser-", dir=PROJECT) as temp:
            root = Path(temp) / "library $tick`'s"
            source = root / "incoming"
            source.mkdir(parents=True)
            a, b = source / "part-a.bin", source / "part-b.bin"
            a.write_bytes(b"part A fixture\0")
            b.write_bytes(b"part B fixture\0")
            (root / "archive").mkdir()
            (root / "archive" / "existing.txt").write_text("existing destination fixture", encoding="utf-8")
            probe = root / "_organize" / "probe"
            probe.mkdir(parents=True)
            (probe / "group_fixture.json").write_text(json.dumps({
                "path": str(source), "groups": [{"name": "Sample Set", "units": ["part-a.bin", "part-b.bin"]}]
            }), encoding="utf-8")
            (probe / "units_fixture.json").write_text(json.dumps({
                "path": str(source), "loose_files_as_units": [str(a), str(b)]
            }), encoding="utf-8")
            fingerprint = group_key({"name": "Sample Set", "units": ["part-a.bin", "part-b.bin"]})
            decisions = root / "decisions.json"
            decisions.write_text(json.dumps({
                "root": str(root), "nodes": [{"path": str(source), "groups": [{
                    "id": f"{fingerprint}:0", "fingerprint": fingerprint,
                    "suggest": {"mode": "move", "target": str(root / "archive"),
                                "targetLabel": "archive", "tier": "direct"}
                }]}]
            }), encoding="utf-8")
            board = Path(temp) / "review.html"
            env = os.environ.copy()
            if env.get("TIDY_FILE_TREE_BROWSER_USE_INSTALLED") != "1":
                env["PYTHONPATH"] = str(PROJECT) + os.pathsep + env.get("PYTHONPATH", "")
            env["LOCALAPPDATA"] = str(Path(temp) / "appdata")
            env["XDG_STATE_HOME"] = str(Path(temp) / "state")
            generated = subprocess.run([sys.executable, "-m", "tidy_file_tree", "ui", str(root),
                                        "--decisions", str(decisions), "--out", str(board), "--lang", "en"],
                                       cwd=temp, env=env, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(generated.returncode, 0, generated.stderr)
            self.assertTrue(board.is_file())
            originals = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (a, b)}

            with sync_playwright() as p:
                chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
                edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
                executable = chrome if chrome.is_file() else edge if edge.is_file() else None
                browser = p.chromium.launch(executable_path=str(executable) if executable else None)
                page = browser.new_page(accept_downloads=True)
                page.set_default_timeout(5000)
                page.goto(board.as_uri())
                page.locator('#detailButton').click()
                card = page.locator("article.card").filter(has=page.get_by_role("heading", name="Sample Set"))
                card.locator("summary").click()
                first_key = card.locator("button.port[data-source][data-unit]").first.get_attribute("data-unit")
                page.evaluate("""([path,key,destination]) => {
                    localStorage.setItem('packtidy-wires-v1:' + path,JSON.stringify([[key,destination]]));
                    localStorage.setItem('packtidy-theme','dark');
                }""", [str(root), first_key, str(root / "archive")])
                page.reload()
                page.locator('#detailButton').click()
                self.assertEqual(page.evaluate("window.foState().linked"), 0)
                self.assertIn("1 invalidated saved assignment", page.locator("#staleMetric").inner_text())
                self.assertEqual(page.locator("html").get_attribute("data-theme"), "dark")
                self.assertEqual(page.evaluate("localStorage.getItem('tidy-file-tree-theme')"), "dark")
                page.evaluate("""path => {
                    localStorage.setItem('tidy-file-tree-wires-v2:' + path,'[]');
                    localStorage.setItem('tidy-file-tree-theme','light');
                }""", str(root))
                page.reload()
                page.locator('#detailButton').click()
                self.assertEqual(page.evaluate("window.foState().linked"), 0)
                self.assertEqual(page.locator("html").get_attribute("data-theme"), "light")
                self.assertIn("TidyFileTree", page.title())
                self.assertEqual(page.locator("html").get_attribute("lang"), "en")
                self.assertEqual(page.locator("#groupSearch").get_attribute("placeholder"), "Group or source")
                archive_target = page.locator("[data-target]").filter(has=page.locator(".target-label", has_text="archive"))
                page.locator("#groupSearch").fill("Sample Set")
                card.locator("summary").click()
                card.locator("button.port[data-source][data-unit]").first.click()
                self.assertEqual(page.locator('[data-target="@keep"] .target-label').inner_text(), "Keep in place")
                page.locator('[data-target="@keep"] .target-port').click()
                self.assertIn('"linked":1', page.evaluate("JSON.stringify(window.foState())"))

                page.locator("#reviewButton").click()
                page.locator("#reviewList summary").click()
                self.assertIn("Unassigned", page.locator("#reviewText").inner_text())
                page.locator("#review form button").click()
                page.locator("#language").select_option("zh-CN")
                self.assertEqual(page.locator("#groupSearch").get_attribute("placeholder"), "分组或来源")
                self.assertEqual(page.evaluate("window.foState().linked"), 1)
                self.assertEqual(card.locator("h3").inner_text(), "Sample Set")

                card.locator("button.port.group-port[data-source]").click()
                page.locator("#groupSearch").fill("no matching group")
                self.assertIn("已取消选择", page.locator("#hint").inner_text())
                archive_target.first.locator(".target-port").click()
                self.assertEqual(page.evaluate("window.foState().linked"), 1)
                page.locator("#groupSearch").fill("Sample Set")

                page.locator("#reviewButton").click()
                page.locator("#reviewList summary").click()
                self.assertIn("未安排", page.locator("#reviewText").inner_text())
                page.locator("#review form button").click()
                # The ordinary group action fills the unassigned unit while
                # retaining the first unit's explicit Keep assignment.
                card.locator("button.port.group-port[data-source]").click()
                page.locator("#targetSearch").fill("archive")
                archive_target.first.locator(".target-port").click()
                state = page.evaluate("window.foState()")
                self.assertEqual(state["linked"], 2)
                self.assertCountEqual(list(state["placements"].values()), ["@keep", str(root / "archive")])

                # Exercise the visible action history controls without relying on internals.
                undo = page.locator("#undoButton")
                redo = page.locator("#redoButton")
                undo.click()
                self.assertEqual(page.evaluate("window.foState().linked"), 1)
                redo.click()
                self.assertEqual(page.evaluate("window.foState().linked"), 2)

                card.locator('button[data-action="override-group"]').click()
                page.once("dialog", lambda dialog: dialog.accept())
                archive_target.first.locator(".target-port").click()
                self.assertEqual(list(page.evaluate("Object.values(window.foState().placements)")),
                                 [str(root / "archive")] * 2)
                undo.click()
                self.assertCountEqual(page.evaluate("Object.values(window.foState().placements)"),
                                      ["@keep", str(root / "archive")])

                page.locator("#reviewButton").click()
                self.assertFalse(page.locator('#reviewExtras').evaluate('d=>d.open'))
                page.locator('#reviewExtras summary').click()
                root_arg = str(root).replace("'", "''") if os.name == "nt" else str(root).replace("'", "'\"'\"'")
                self.assertIn(f"tidy-file-tree apply '{root_arg}' --actions", page.locator("#previewCmdText").inner_text())
                correction = page.locator(".correction-row").filter(has=page.locator('[data-correction="what"]'))
                self.assertEqual(correction.count(), 1)
                correction.locator('[data-correction="what"]').fill("user-confirmed retained sample")
                with page.expect_download() as correction_download:
                    page.locator("#downloadCorrections").click()
                corrections_file = Path(temp) / "corrections.tsv"
                correction_download.value.save_as(corrections_file)
                correction_text = corrections_file.read_text(encoding="utf-8")
                self.assertIn("user-confirmed retained sample", correction_text)
                self.assertIn("Sample Set", correction_text)
                self.assertIn("incoming", correction_text)
                self.assertNotIn(str(a), correction_text)
                with page.expect_download() as download_info:
                    page.locator("#downloadActions").click()
                action_file = Path(temp) / "actions.tsv"
                self.assertEqual(download_info.value.suggested_filename, "tidy-file-tree-actions.tsv")
                download_info.value.save_as(action_file)
                self.assertIn("part-b.bin", action_file.read_text(encoding="utf-8"))
                self.assertNotIn("part-a.bin", action_file.read_text(encoding="utf-8"))
                receipt = Path(temp) / "receipt.json"
                cli = lambda *args: subprocess.run([sys.executable, "-m", "tidy_file_tree", *map(str, args)],
                                                    cwd=temp, env=env, check=True, capture_output=True,
                                                    text=True, encoding="utf-8")
                cli("apply", root, "--actions", action_file, "--dry-run", "--receipt", receipt)
                cli("apply", root, "--actions", action_file, "--receipt", receipt)
                self.assertTrue(a.exists())
                self.assertFalse(b.exists())
                self.assertEqual(hashlib.sha256(a.read_bytes()).hexdigest(), originals[a])
                self.assertEqual(hashlib.sha256((root / "archive" / b.name).read_bytes()).hexdigest(), originals[b])
                cli("undo", "--journal", root / "_organize" / "journal.tsv", "--last")
                self.assertEqual(hashlib.sha256(a.read_bytes()).hexdigest(), originals[a])
                self.assertEqual(hashlib.sha256(b.read_bytes()).hexdigest(), originals[b])
                browser.close()

    def test_saved_wires_expire_when_a_source_is_replaced(self):
        with tempfile.TemporaryDirectory(prefix=".tidy-file-tree-wire-", dir=PROJECT) as temp:
            workspace = Path(temp)
            root = workspace / "library"
            source = root / "incoming"
            archive = root / "archive"
            probe = root / "_organize" / "probe"
            for folder in (probe, source, archive):
                folder.mkdir(parents=True)
            (archive / "existing.txt").touch()
            replaced = source / "replace.bin"
            stable = source / "stable.bin"
            for item in (replaced, stable):
                item.write_bytes(b"reviewed")
            (probe / "units_wire.json").write_text(json.dumps({
                "path": str(source), "total_units": 2,
                "loose_files_as_units": [replaced.name, stable.name],
            }), encoding="utf-8")
            (probe / "group_wire.json").write_text(json.dumps({
                "path": str(source), "groups": [{"name": "Wire Set", "units": [replaced.name, stable.name]}],
            }), encoding="utf-8")
            board = workspace / "review.html"
            snapshot = workspace / "decisions.json"
            fingerprint = group_key({"name": "Wire Set", "units": [replaced.name, stable.name]})
            snapshot.write_text(json.dumps({
                "root": str(root), "nodes": [{"path": str(source), "groups": [{
                    "id": f"{fingerprint}:0", "fingerprint": fingerprint,
                    "suggest": {"mode": "new", "newName": "Transient Suggestion", "needsCheck": True},
                }]}],
            }), encoding="utf-8")
            env = os.environ.copy()
            if env.get("TIDY_FILE_TREE_BROWSER_USE_INSTALLED") != "1":
                env["PYTHONPATH"] = str(PROJECT) + os.pathsep + env.get("PYTHONPATH", "")
            env["LOCALAPPDATA"] = str(workspace / "appdata")
            env["XDG_STATE_HOME"] = str(workspace / "state")

            def regenerate():
                command = [sys.executable, "-m", "tidy_file_tree", "ui", str(root),
                           "--out", str(board), "--lang", "en"]
                if snapshot.exists():
                    command.extend(["--decisions", str(snapshot)])
                result = subprocess.run(command, cwd=temp, env=env, capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)

            regenerate()
            with sync_playwright() as playwright:
                chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
                edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
                executable = chrome if chrome.is_file() else edge if edge.is_file() else None
                browser = playwright.chromium.launch(executable_path=str(executable) if executable else None)
                page = browser.new_page(accept_downloads=True)
                page.set_default_timeout(5000)
                page.goto(board.as_uri())
                page.locator('#planRisks').click()
                page.locator('[data-risk]').first.click()
                expect(page.locator('#pageRows')).to_contain_text('Wire Set')
                page.keyboard.press('Escape')
                page.locator('#detailButton').click()
                automatic_target = page.get_by_role("button", name="Assign to Transient Suggestion", exact=True)
                expect(automatic_target).to_be_visible()
                page.locator("article.card button.group-port[data-source]").click()
                custom_label = "personal $tick`'s"
                page.locator("#newTargetInput").fill(custom_label)
                page.locator("#newTargetForm button[type=submit]").click()
                custom_target = page.locator("[data-target]").filter(has=page.locator(".target-label", has_text=custom_label))
                custom_target.first.locator(".target-port").click()
                self.assertEqual(page.evaluate("window.foState().linked"), 2)
                snapshot.unlink()
                regenerate()
                page.reload()
                page.locator('#detailButton').click()
                self.assertEqual(page.evaluate("window.foState().linked"), 2)
                self.assertEqual(automatic_target.count(), 0)
                custom_target = page.locator("[data-target]").filter(has=page.locator(".target-label", has_text=custom_label))
                self.assertTrue(custom_target.is_visible())

                replacement = workspace / "new.bin"
                replacement.write_bytes(b"a different file at the same path")
                replacement.replace(replaced)
                regenerate()
                page.reload()
                page.locator('#detailButton').click()
                self.assertEqual(page.evaluate("window.foState().linked"), 1)
                self.assertIn("1 invalidated saved assignment", page.locator("#staleMetric").inner_text())
                page.locator("#reviewButton").click()
                with page.expect_download() as download_info:
                    page.locator("#downloadActions").click()
                actions = download_info.value.path().read_text(encoding="utf-8")
                self.assertIn(str(stable), actions)
                self.assertNotIn(str(replaced), actions)
                page.locator("#review form button").click()
                page.locator("article.card button.group-port[data-source]").click()
                custom_target.first.locator(".target-port").click()
                self.assertEqual(page.evaluate("window.foState().linked"), 2)
                self.assertTrue(page.locator("#staleMetric").is_hidden())
                page.reload()
                page.locator('#detailButton').click()
                self.assertEqual(page.evaluate("window.foState().linked"), 2)
                browser.close()


if __name__ == "__main__":
    unittest.main()
