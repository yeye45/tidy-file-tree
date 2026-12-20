"""Browser acceptance for execution history summaries."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    sync_playwright = None

PROJECT = Path(__file__).resolve().parents[1]


@unittest.skipIf(sync_playwright is None, "Playwright is required for browser history checks")
class HistorySummaryBrowser(unittest.TestCase):
    def test_real_actions_summary_and_filtered_record_jump(self):
        with tempfile.TemporaryDirectory(prefix=".tidy-history-summary-", dir=PROJECT) as temp:
            base = Path(temp)
            root = base / "root"
            root.mkdir()
            source = root / "item.txt"
            source.write_text("fixture", encoding="utf-8")
            archive = root / "Archive"
            archive.mkdir()
            actions = base / "actions.tsv"
            actions.write_text(f"op\tsrc\tdst\treason\nmove\t{source}\t{archive}\tfixture\n", encoding="utf-8")
            env = dict(os.environ, LOCALAPPDATA=str(base / "local"), XDG_STATE_HOME=str(base / "state"),
                       PYTHONIOENCODING="utf-8")
            if env.get("TIDY_FILE_TREE_BROWSER_USE_INSTALLED") != "1":
                env["PYTHONPATH"] = str(PROJECT) + os.pathsep + env.get("PYTHONPATH", "")
            cli = [sys.executable, "-m", "tidy_file_tree"]

            def run(*args):
                result = subprocess.run(cli + list(map(str, args)), cwd=base, env=env,
                                         capture_output=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

            run("apply", root, "--actions", actions)
            run("undo", "--journal", root / "_organize" / "journal.tsv", "--last")
            run("undo", "--journal", root / "_organize" / "journal.tsv", "--last")
            report = base / "history.html"
            run("history", root, "--out", report, "--lang", "en")
            with sync_playwright() as p:
                chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
                edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
                executable = next((str(x) for x in (chrome, edge) if x.is_file()), None)
                browser = p.chromium.launch(executable_path=executable)
                page = browser.new_page(viewport={"width": 390, "height": 844})
                page.goto(report.as_uri())
                brief = page.locator("#historyBrief")
                expect(brief).to_contain_text("1 successful move operations")
                expect(brief).to_contain_text("1 successful undo operations")
                expect(brief).to_contain_text("1 successful redo operations")
                expect(brief).to_contain_text("Archive (1)")
                self.assertEqual(page.evaluate("summaryParent('C:\\\\item.txt')"), "C:\\")
                self.assertEqual(page.evaluate("summaryParent('/archive/item.txt')"), "/archive")
                self.assertEqual(page.evaluate("summaryParent('item.txt')"), ".")
                seq = page.locator("#historyBrief [data-brief-seq]").get_attribute("data-brief-seq")
                page.locator("#modeJournal").click()
                page.locator("#kind").select_option("rename")
                expect(page.locator("#result")).to_contain_text("No operations match")
                page.locator(f'#historyBrief [data-brief-seq="{seq}"]').click()
                expect(page.locator(f"#operation-{seq}")).to_be_visible()
                expect(page.locator(f"#operation-{seq}")).to_contain_text("item.txt")
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                browser.close()
