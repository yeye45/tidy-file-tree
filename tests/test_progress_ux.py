"""Focused browser checks for the plain language progress summary."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'core'))
import progress


@unittest.skipIf(sync_playwright is None, 'Playwright is not available')
class ProgressUxBrowserTests(unittest.TestCase):
    def test_summary_explains_action_record_and_stale_state_in_both_languages(self):
        candidates = [Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe'),
                      Path(r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe')]
        executable = next((str(path) for path in candidates if path.is_file()), None)

        with tempfile.TemporaryDirectory(prefix='.progress-ux-', dir=PROJECT) as folder:
            root = Path(folder) / 'disk'
            root.mkdir()
            with mock.patch.dict(os.environ, {'LOCALAPPDATA': str(Path(folder) / 'state'),
                                                'XDG_STATE_HOME': str(Path(folder) / 'state')}):
                snapshot = progress.collect_snapshot(root)
            snapshot['nextStep'] = {'id': 'review_plan', 'actor': 'user', 'count': 2}
            snapshot['latestEventAt'] = (datetime.now(timezone.utc) - timedelta(minutes=6)).isoformat()
            snapshot['stages']['s5']['done'] = 2
            started = (datetime.now(timezone.utc) - timedelta(minutes=10)).timestamp() * 1000
            html = progress.render_page({'lang': 'zh-CN', 'live': True, 'startedAtMs': started},
                                        snapshot).decode('utf-8')

            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=executable)
                page = browser.new_page(viewport={'width': 390, 'height': 844})
                page.set_content(html)
                self.assertIn('确认要整理的项目和去向', page.locator('#nextStepBanner').inner_text())
                self.assertIn('需要你操作', page.locator('#nextStepBanner').inner_text())
                self.assertIn('已记录 2 项文件操作', page.locator('#nextStepBanner').inner_text())
                self.assertIn('回到整理对话检查', page.locator('#nextStepBanner').inner_text())
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), 390)

                page.locator('#langSelect').select_option('en')
                self.assertIn('Your action needed', page.locator('#nextStepBanner').inner_text())
                self.assertIn('Return to the organization conversation', page.locator('#nextStepBanner').inner_text())
                page.locator('#themeBtn').click()
                self.assertEqual(page.locator('html').get_attribute('data-theme'), 'dark')
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), 390)

                snapshot['nextStep'] = {'id': 'start_analysis', 'actor': 'auto', 'count': 1}
                resumed = datetime.now(timezone.utc).timestamp() * 1000
                html_auto = progress.render_page({'lang': 'en', 'live': True, 'startedAtMs': resumed},
                                                 snapshot).decode('utf-8')
                auto_page = browser.new_page(viewport={'width': 390, 'height': 844})
                auto_page.evaluate('''() => {
                    window.EventSource = class {close() {}};
                    window.setInterval = refresh => {window.refreshTime = refresh;};
                }''')
                auto_page.set_content(html_auto)
                self.assertIn('No action needed from you now', auto_page.locator('#nextStepBanner').inner_text())
                self.assertNotIn('agent is running', auto_page.locator('#nextStepBanner').inner_text().lower())
                self.assertEqual(auto_page.locator('.stale-note').count(), 0)
                # An idle stream sends no new records when a timestamp becomes stale.
                auto_page.evaluate('''() => {
                    const start = Date.now();
                    Date.now = () => start + 6 * 60 * 1000;
                    window.refreshTime();
                }''')
                self.assertIn('5 minutes', auto_page.locator('.stale-note').inner_text())
                auto_page.evaluate('''() => {
                    snap.latestEventAt = new Date(Date.now()).toISOString();
                    render();
                }''')
                self.assertEqual(auto_page.locator('.stale-note').count(), 0)
                auto_page.evaluate('''() => {
                    const now = Date.now();
                    Date.now = () => now + 6 * 60 * 1000;
                    window.refreshTime();
                }''')
                self.assertIn('5 minutes', auto_page.locator('.stale-note').inner_text())
                browser.close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
