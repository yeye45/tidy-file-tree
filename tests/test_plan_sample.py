"""Quick plan sample assets are safe to embed and expose the promised hooks."""
import json
from pathlib import Path
import shutil
import subprocess
import unittest

PROJECT = Path(__file__).resolve().parents[1]


class PlanSampleCase(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js is unavailable')
    def test_sample_script_parses_and_uses_existing_board_hooks(self):
        script = PROJECT / 'core' / 'plan_sample.js'
        subprocess.run(['node', '--check', str(script)], check=True, capture_output=True, text=True)
        source = script.read_text(encoding='utf-8')
        for hook in ('function showSample(summary)', 'allowedAssignment(', 'snapshot();',
                     'save(); refresh();', 'bindFeedback({kind:\'section\''):
            self.assertIn(hook, source)
        self.assertIn('data-sample-details', source)

    @unittest.skipUnless(shutil.which('node'), 'Node.js is unavailable')
    def test_batches_feedback_and_single_unit_draft_edit(self):
        harness = r'''const fs=require('fs'),vm=require('vm');
const source=fs.readFileSync(process.argv[1],'utf8');
const events={}, controls=new Map(); let html='', feedback=null, details=0, saves=0, refreshes=0;
const body={querySelector(sel){return controls.get(sel)}};
const overview={close(){}};
const ctx={
  t:(s,v={})=>s.replace(/\{([a-z]+)\}/g,(_,k)=>v[k]??k), esc:s=>String(s??''),
  targets:new Map([['A',{label:'Alpha'}],['B',{label:'Beta'}],['C',{label:'Gamma'}],['@keep',{label:'Keep'}]]), KEEP:'@keep',
  allowedAssignment:()=>true, places:new Map([['k1','B'],['k2','A'],['s0','B']]), groups:[],
  openOverview:(title,value)=>{html=value; controls.clear(); for(const match of value.matchAll(/data-sample-(target|search|apply|feedback|details)="(\d+)"/g)){
    const key=`[data-sample-${match[1]}="${match[2]}"]`; if(match[1]==='target') controls.set(key,{value:'',length:0,replaceChildren(){this.options=[];this.length=0},add(o){this.options??=[];this.options.push(o);this.length++},setCustomValidity(){},reportValidity(){}});
    else controls.set(key,{value:'',onclick:null,oninput:null}); }
  }, $:id=>id==='overviewBody'?body:overview,
  Option:function(label,value){this.label=label;this.value=value}, showDetails:()=>details++,
  feedbackForm:()=>'<form>',bindFeedback:(spec,title)=>feedback={spec,title},
  snapshot(){},save(){saves++},refresh(){refreshes++},selectionNotice:'',
  computeConflicts:()=>new Map(), plannedActions:()=>[], normalizePath:x=>x,
  selectionNotice:'', label:x=>String(x), state:()=>({}), sourceTitle:()=>''
};
const rows=Array.from({length:12},(_,i)=>{const u={key:'k'+i,source:'src'+i,sourceWitness:'w',relative:'file'+i};const sibling={key:'s'+i,source:'sib'+i,sourceWitness:'w',relative:'sibling'+i};const g={id:'g'+i,name:'group'+i,keys:[u.key,sibling.key],units:[u,sibling],feedbackId:'f'+i};return {section:{title:'Section'},row:{u,g,dest:'A'}}});
vm.createContext(ctx); vm.runInContext(source,ctx); const summary={sections:[{rows:rows.map(x=>x.row)}]};
summary.sections=[{title:'Section',rows:rows.map(x=>x.row)}]; ctx.showSample(summary); const first=html; controls.get('[data-sample-details="0"]').onclick(); if(details!==1)throw Error('details');
controls.get('[data-sample-target="0"]').value='C'; controls.get('[data-sample-apply="0"]').onclick();
if(ctx.places.get('k0')!=='C'||ctx.places.get('s0')!=='B'||ctx.places.get('k1')!=='B'||saves!==1||refreshes!==1)throw Error('single unit edit '+JSON.stringify([...ctx.places])+' '+saves+' '+refreshes);
ctx.showSample(summary); if(first===html||([...html.matchAll(/data-sample-details=/g)].length!==4))throw Error('last partial batch');
controls.get('[data-sample-feedback="0"]').onclick(); if(!feedback||feedback.spec.scope!=='Section'||!feedback.spec.groups[0].startsWith('f'))throw Error('feedback '+JSON.stringify(feedback));
ctx.showSample(summary); if([...html.matchAll(/data-sample-details=/g)].length!==8)throw Error('batch did not restart');
ctx.showSample({sections:[{title:'Small',rows:rows.slice(0,2).map(x=>x.row)}]}); if(html.includes('sampleAgain'))throw Error('single batch should not offer rotation');
'''
        script = PROJECT / 'core' / 'plan_sample.js'
        result = subprocess.run(['node', '-e', harness, str(script)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_sample_translations_are_flat_chinese_to_english(self):
        messages = json.loads((PROJECT / 'core' / 'plan_sample.en.json').read_text(encoding='utf-8'))
        self.assertTrue(messages)
        self.assertTrue(all(isinstance(key, str) and isinstance(value, str)
                            for key, value in messages.items()))
        source = (PROJECT / 'core' / 'plan_sample.js').read_text(encoding='utf-8')
        for key in messages:
            self.assertIn(f"t('{key}'", source)


if __name__ == '__main__':
    unittest.main()
