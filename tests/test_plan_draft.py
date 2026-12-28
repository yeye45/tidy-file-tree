"""Live edits survive a new server without becoming an executable plan."""
from contextlib import closing, contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
from urllib.request import urlopen

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'core'))

import executor
import plan_draft
import progress
import ui
from safety import SafetyError

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    sync_playwright = None


@contextmanager
def live(root):
    server, url = progress.make_server(root, 'en')
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield url
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


class LiveDraftTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='.organizer-test-board-', dir=PROJECT)
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        env = patch.dict(os.environ, LOCALAPPDATA=str(base / 'state'), XDG_STATE_HOME=str(base / 'state'))
        env.start()
        self.addCleanup(env.stop)
        self.root = base / 'root'
        self.root.mkdir()
        self.journal = executor.Journal(self.root)
        self.state = self.journal.state_dir
        self.path = self.state / 'review' / 'draft.json'

    def fixture(self):
        probe = self.state / 'probe'
        probe.mkdir(parents=True)
        for name in ['Alpha', 'Beta', 'RenameMe', 'Unverified']:
            folder = self.root / name
            folder.mkdir()
            data = dict(path=str(folder), action='ask' if name == 'Unverified' else 'keep')
            if name == 'RenameMe':
                data.update(action='rename', rename_to='Renamed')
            (probe / f'probe_{name}.json').write_text(json.dumps(data), encoding='utf-8')
        board = ui.board_for_root(self.journal)
        self.index = plan_draft.BoardIndex(board)
        self.units = {g['name']: g['units'][0] for n in board['nodes'] for g in n['groups']}
        self.revision = plan_draft.load(self.journal, self.index)['revision']

    def choice(self, name, target):
        u = self.units[name]
        return [u['draftKey'], target, u['sourceWitness']]

    def save(self, places, targets=()):
        return plan_draft.update(self.journal, self.index,
                                 dict(revision=self.revision, places=places, customTargets=list(targets)))

    def reload(self):
        index = plan_draft.BoardIndex(ui.board_for_root(self.journal))
        return plan_draft.load(self.journal, index)

    def test_only_explicit_same_origin_edits_write_and_do_not_rebuild_board(self):
        with live(self.root) as url:
            with urlopen(url + 'workbench') as response:
                self.assertEqual(response.status, 200)
            self.assertFalse(self.state.exists())
            self.fixture()
            with urlopen(url + 'workbench') as response:
                self.assertEqual(response.status, 200)
            self.assertFalse(self.path.parent.exists())
            parts = urlsplit(url)
            origin = 'http://' + parts.netloc
            body = json.dumps(dict(revision=self.revision, places=[self.choice('Alpha', '@keep')],
                                   customTargets=[]))

            def post(source=origin, path=parts.path + 'draft'):
                with closing(HTTPConnection(parts.netloc, timeout=10)) as client:
                    client.request('POST', path, body, {'Content-Type': 'application/json', 'Origin': source})
                    return client.getresponse().status

            self.assertEqual(post('https://example.org'), 403)
            self.assertEqual(post(path='/draft'), 404)
            self.assertFalse(self.path.exists())
            with patch.object(ui, 'build_board', side_effect=AssertionError('unexpected rescan')):
                self.assertEqual(post(), 200)
                self.assertEqual(post(), 409)
            self.assertTrue(self.path.is_file())
            self.assertFalse((self.state / executor.WORKBENCH_PLAN).exists())
            self.assertFalse(self.journal.path.exists())
            self.assertFalse(self.journal.mirror_dir.exists())

    def test_restore_rechecks_sources_protection_and_rename(self):
        self.fixture()
        entries = [self.choice('Alpha', '@keep'), self.choice('Beta', str(self.root / 'Books')),
                   self.choice('RenameMe', '@rename:' + str(self.root / 'Renamed'))]
        self.save(entries, ['Books'])
        self.assertEqual(self.reload()['places'], entries)
        (self.root / 'Alpha' / 'added.txt').touch()
        (self.root / 'Renamed').mkdir()
        (self.state / 'policy.json').write_text(json.dumps(dict(no_go_zones=['Books'])), encoding='utf-8')
        restored = self.reload()
        self.assertFalse(restored['customTargets'])
        self.assertTrue(restored['skipped'])
        self.assertEqual(restored['places'], [[k, None, None] for k, _, _ in entries])
        (self.state / 'policy.json').write_text(json.dumps(dict(no_go_zones=['Beta', 'Books'])), encoding='utf-8')
        self.assertNotIn(entries[1][0], str(self.reload()))
        self.assertFalse((self.root / 'Books').exists())

    def test_invalid_targets_foreign_files_and_old_revisions_do_not_replace_drafts(self):
        self.fixture()
        (self.root / 'file.txt').touch()
        for label in ('../Outside', '/abs', 'C:/abs', 'file.txt/subdir', 'a/..', 'x//y',
                      'nested/_organize', 'bad.', 'a/CON.txt', 'x\\y', 'bad:stream'):
            with self.subTest(label=label), self.assertRaises(SafetyError):
                self.save([], [label])
        entry = self.choice('Beta', '@keep')
        for invalid in ([entry, entry], [self.choice('Alpha', str(self.root.parent))],
                        [self.choice('RenameMe', '@rename:changed')], [[entry[0], '@keep', 'stale']]):
            with self.assertRaises(SafetyError):
                self.save(invalid)
        self.assertFalse(self.path.exists())
        original = self.revision
        self.revision = self.save([entry])['revision']
        self.save([])
        self.revision = original
        with self.assertRaises(plan_draft.Conflict):
            self.save([entry])
        self.assertEqual(self.reload()['places'], [])
        self.path.write_text('{"unrelated":true}', encoding='utf-8')
        with self.assertRaises(SafetyError):
            self.save([entry])
        self.assertEqual(self.path.read_text(), '{"unrelated":true}')

    @unittest.skipIf(sync_playwright is None, 'requires playwright')
    def test_chrome_restart_keep_custom_folder_undo_clear_and_stale_tab(self):
        self.fixture()
        chrome = Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe')
        edge = Path(r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe')
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=next((str(p) for p in (chrome, edge) if p.is_file()), None))
            page = browser.new_context().new_page()
            page.set_default_timeout(7000)
            page.add_init_script("Storage.prototype.setItem = () => { throw new Error('blocked') }")

            def edit(name):
                page.locator('#listSearch').fill(name)
                page.locator('[data-edit-row]').click()

            with live(self.root) as url:
                page.goto(url + 'workbench')
                stale = page.context.new_page()
                stale.goto(url + 'workbench')
                page.locator('#planList').click()
                edit('Alpha')
                page.locator('#itemKeep').click()
                edit('Beta')
                page.locator('#itemTarget').select_option('@new')
                page.locator('#itemNew').fill('Books/Notes')
                page.locator('#itemApply').click()
                page.keyboard.press('Escape')
                page.evaluate("() => {document.querySelector('#undoButton').click(); document.querySelector('#redoButton').click()}")
                expect(page.locator('#saveState')).to_be_hidden()
                page.locator('#planList').click()
                edit('Unverified')
                page.locator('#itemKeep').click()
                expect(page.locator('#saveState')).to_contain_text('without verified sources')
                stale.locator('#planList').click()
                stale.locator('#listSearch').fill('Alpha')
                stale.locator('[data-edit-row]').click()
                stale.locator('#itemKeep').click()
                expect(stale.locator('#saveState')).to_contain_text('changed elsewhere')
                stale.close()
            with live(self.root) as reopened:
                self.assertNotEqual(urlsplit(url).port, urlsplit(reopened).port)
                page.goto(reopened + 'workbench')
                self.assertCountEqual(page.evaluate('Object.values(foState().placements)'),
                                      ['@keep', str(self.root / 'Books' / 'Notes')])
                page.locator('#planList').click()
                for name in ['Beta', 'Alpha']:
                    edit(name)
                    page.locator('#itemUnset').click()
                expect(page.locator('#saveState')).to_be_hidden()
                page.reload()
                self.assertEqual(page.evaluate('foState().linked'), 0)
                page.locator('#planList').click()
                edit('Beta')
                expect(page.locator('#itemTarget')).to_contain_text('Books/Notes')
            browser.close()
        self.assertFalse((self.root / 'Books').exists())
        self.assertFalse((self.state / executor.WORKBENCH_PLAN).exists())


if __name__ == '__main__':
    unittest.main()
