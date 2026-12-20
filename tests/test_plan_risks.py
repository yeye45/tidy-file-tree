#!/usr/bin/env python3
"""Contract checks for the embedded plan risk panel."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "core" / "plan_risks.js"
EN = ROOT / "core" / "plan_risks.en.json"


class TestPlanRisks(unittest.TestCase):
    def test_flat_translation_entries_cover_rendered_labels(self):
        translations = json.loads(EN.read_text(encoding="utf-8"))
        self.assertTrue(all(isinstance(k, str) and isinstance(v, str)
                            for k, v in translations.items()))
        self.assertTrue(all(not isinstance(v, (dict, list)) for v in translations.values()))
        source = JS.read_text(encoding="utf-8")
        for key in translations:
            self.assertIn(key, source)

    def test_all_issue_categories_and_existing_handlers_are_used(self):
        source = JS.read_text(encoding="utf-8")
        for category in ("path", "stale", "ai", "evidence", "protected", "stage"):
            self.assertIn(f"'{category}'", source)
        for handler in ("showReview()", "showRows(", "protectedButton"):
            self.assertIn(handler, source)
        self.assertIn('id="planRisks"', source)
        self.assertIn("esc(p.name)", source)

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
    def test_conflict_without_questions_routes_to_specific_groups(self):
        source = JS.read_text(encoding="utf-8")
        script = r"""
const vm = require('node:vm'), fs = require('node:fs'), assert = require('node:assert/strict');
const g1={id:'conflict-1',keys:['a'],status:'conflict',_hay:'conflict item'};
const g2={id:'evidence-1',keys:['b'],status:'open',_hay:'evidence item'};
let riskClick, routed;
const ctx={groups:[g1,g2],DATA:{protectedNodes:[],stageConflicts:[]},currentConflicts:new Map(),
  unresolvedPlaces:()=>new Set(), t:x=>x, number:String, pageSlice:(rows)=>({rows,nav:''}),
  openOverview(){}, $:()=>({set onclick(fn){riskClick=fn}}), esc:x=>x, groupLink:g=>g.id,
  showRows:(title,rows)=>{routed={title,rows}}, showReview(){throw Error('unexpected review')},
  showChoices(){throw Error('empty choices must not be used')}, showOverview(){}, showProtected(){}};
vm.createContext(ctx); vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const s={unresolved:[g1,g2],conflicts:1,questions:[]};
assert.match(ctx.riskButton(s),/· 2</);
ctx.showRisks(s);
const event={target:{closest:()=>({dataset:{risk:'0'}})}};
 riskClick(event);
assert.equal(routed.title,'AI 意见冲突');
assert.deepEqual(Array.from(routed.rows),[g1]);
"""
        run = subprocess.run(["node", "-e", script, str(JS)], cwd=ROOT,
                             capture_output=True, text=True, encoding="utf-8",
                             errors="replace", check=False)
        self.assertEqual(run.returncode, 0, run.stderr or run.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
