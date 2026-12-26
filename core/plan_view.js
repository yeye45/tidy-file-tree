// Embedded in the offline and live review boards. Group only by explicit paths and agent IDs.
let planPage = 0;
const inPlan = () => document.body.classList.contains('summary-mode');
const number = n => n.toLocaleString(language);
function pageSlice(rows, requested, size) {
  const count = Math.ceil(rows.length / size);
  const pos = Math.max(0, Math.min(requested, count - 1));
  const nav = count < 2 ? '' : `<div class="plan-pager">
    <button data-page="${pos-1}" ${pos ? '' : 'disabled'}>${t('上一页')}</button>
    ${pos+1} / ${count}
    <button data-page="${pos+1}" ${pos+1<count ? '' : 'disabled'}>${t('下一页')}</button></div>`;
  return {rows:rows.slice(pos*size,(pos+1)*size),nav};
}
function showDetails(id,tab) {
  if ($('overview').open) $('overview').close();
  document.body.classList.remove('summary-mode');
  active = pointer = filterTarget = null;
  $('groupSearch').value = $('targetSearch').value = '';
  currentTab = id ? 'all' : tab || 'all';
  leftLimit = 50;
  focusedGroupId = id || null;
  if (id) openGroups.add(id);
  refresh();
  $('left').scrollTop = 0;
  if (id) $('left').querySelector('.focused')?.scrollIntoView({block:'center'});
  $('planButton').focus();
}
$('planButton').onclick = () => {
  document.body.classList.add('summary-mode');
  active = pointer = hoverFocus = null;
  $('left').replaceChildren();
  $('right').replaceChildren();
  $('wires').replaceChildren();
  refresh();
  $('plan').focus();
};

function planSummary(batch) {
  const candidates = new Set(batch);
  const sections = new Map(), questions = new Map(), notes = new Set(), unresolved = [];
  let moves = 0, kept = 0, renames = 0, draft = 0;
  const newFolders = new Set();
  const splitTopics = new Set();
  for (const g of groups) {
    if (g.reviewQuestion && g.keys.some(k=>places.has(k) || invalidatedPlaces.has(k)))
      splitTopics.add(g.reviewQuestion.id);
  }
  for (const g of groups) {
    const chosen = state(g);
    const suggested = candidates.has(g) ? recommended(g) : null;
    if (needsUser(g)) {
      // Partial assignments must be reviewed separately, never overwritten by a common answer.
      const topic = g.reviewQuestion && !splitTopics.has(g.reviewQuestion.id) && g.reviewQuestion;
      const key = topic ? topic.id : g.id;
      if (!questions.has(key)) questions.set(key,{title:topic?.question || g.name, groups:[],topic});
      questions.get(key).groups.push(g);
    }
    let unavailable = !g.units.length;
    for (const u of g.units) {
      const saved = places.get(u.key);
      const dest = saved || suggested;
      if (!dest || (dest !== KEEP && (!u.source || !u.sourceWitness))) {
        unavailable = true;
        continue;
      }
      if (saved) draft++;
      if (dest === KEEP) kept++;
      else if (g.rename) renames++;
      else {
        moves++;
        if (targets.get(dest)?.new) newFolders.add(dest);
      }
      const top = dest === KEEP ? t('保持原位') : g.rename ? t('已安排改名') : label(dest).split('/')[0];
      const key = dest === KEEP ? KEEP : g.rename ? '@rename' : 'dir:' + normalizePath(top);
      if (!sections.has(key)) sections.set(key,{title:top,folder:key.startsWith('dir:'), rows:[], notes:new Set(), examples:new Set(), suggested:0});
      const section = sections.get(key);
      section.rows.push({g,u,dest,saved});
      if (!saved) section.suggested++;
      if (verified(g) && recommended(g) === dest && (!chosen.count || chosen.target === dest)) {
        const note = g.ai?.planNote || g.ai?.confirmation?.why;
        if (typeof note === 'string' && note.trim()) {
          notes.add(note.trim());
          section.notes.add(note.trim());
        }
        if (g.ai?.example === true) section.examples.add(g);
      }
    }
    if (!needsUser(g) && unavailable) {
      unresolved.push(g);
    }
  }
  const sorted = [...sections.values()].sort((a,b)=>Number(b.folder)-Number(a.folder) || b.rows.length-a.rows.length);
  return {sections:sorted, questions:[...questions.values()], notes:[...notes], unresolved,
    moves,kept,renames,draft,newFolders:newFolders.size};
}
function noteList(notes) {
  return `<ul class="plan-notes">${notes.map(n=>`<li><span>${esc(n)}</span></li>`).join('')}</ul>`;
}
function renderPlan(batch) {
  const s = planSummary(batch);
  const followUps = groups.filter(g=>g.status==='verified' && g.ai?.spaceAdvice && g.suggest.target===KEEP
    && g.keys.every(k=>!places.has(k) || places.get(k)===KEEP));
  const sectionPage = pageSlice(s.sections,planPage,7);
  const totalChoices = s.questions.reduce((n,q)=>n+q.groups.length,0);
  const pending = s.unresolved.length;
  const count = n => `<span class="plan-count">${number(n)}</span>`;
  const folders = sectionPage.rows.map((d,i)=>`<button class="plan-row" data-section="${i}">
    ${d.folder ? '<span class="brand-icon" aria-hidden="true"></span>' : ''}
    <strong>${esc(d.title)}</strong><span class="amount">${t('{count} 项',{count:number(d.rows.length)})}</span><span class="chev">›</span></button>`).join('');
  const actions = s.moves + s.renames;
  const status = [
    t('移动 {count} 项',{count:number(s.moves)}),t('保留 {count} 项',{count:number(s.kept)}),
    s.renames && t('改名 {count} 项',{count:number(s.renames)}),
    s.newFolders && t('新目标目录 {count} 个',{count:number(s.newFolders)})
  ].filter(Boolean).join(' · ');
  $('planContent').innerHTML = `
    <div class="plan-heading"><div><h2>${t('整理方案')}</h2><p>${status}</p></div>
      <div class="plan-actions">
        ${s.sections.some(d=>d.rows.some(r=>!r.g.rename && r.u.sourceWitness)) ? `<button id="planSample">${t('快速抽查')}</button>` : ''}
        ${followUps.length ? `<button id="spaceAdvice">${t('另行处理 {count} 组',{count:followUps.length})}</button>` : ''}
        ${DATA.sizeReport ? `<button id="planSizes">${t('按体积查看')}</button>` : ''}
        ${DATA.comparison ? `<button id="planChanges">${t('对比上一版')}</button>` : ''}
        <button id="detailButton">${t('查看明细与连线')}</button>
      </div></div>
    ${currentConflicts.size ? `<button id="planConflict" class="plan-alert">${t('存在 {count} 处路径冲突',{count:currentConflicts.size})}</button>` : ''}
    ${unresolvedPlaces().length ? `<div class="plan-alert">${esc($('staleMetric').textContent)}</div>` : ''}
    ${DATA.pendingFeedback ? `<p role="status">${t('存在待处理的反馈，当前显示的是提交反馈时的方案。')}</p>` : ''}
    <div class="plan-grid">
      <section class="plan-box"><h3>${t('预计去向')} ${count(s.sections.length)}</h3>
        <p>${t('按顶层目录汇总草稿和可采纳建议。未安排项留在原处。')}</p>
        ${folders || `<p>${t('暂无已安排或可采纳的去向。')}</p>`}${sectionPage.nav}
      </section>
      <div class="plan-side">
        <section class="plan-box"><h3>${t('需你决定')} ${count(s.questions.length)}</h3>
          ${totalChoices ? `<button class="plan-choice" id="choicesButton">${t('查看 {n} 个问题，涉及 {groups} 组',{n:s.questions.length,groups:totalChoices})} ›</button>` : `<p>${t('目前没有需要你决定的问题。')}</p>`}
          ${riskButton(s)}
        </section>
        <section class="plan-box"><h3>${t('AI 整理思路')}</h3>
          ${s.notes.length ? noteList(s.notes.slice(0,4)) : `<p>${t('暂无适用的 AI 说明，可在明细中查看依据。')}</p>`}
          ${s.notes.length ? `<button class="ghost-btn" id="allNotes">${t('查看说明全文')} ›</button>` : ''}
          <div class="plan-menu"><button id="changeRequest" ${groups.length?'':'disabled'}>${t('修改整理要求')}</button>
            ${LIVE ? `<button id="preferencesButton">${t('目录偏好')} · ${DATA.rootPreferences?.notes.length || 0}</button>` : ''}</div>
        </section>
      </div>
    </div>
    <div class="plan-foot"><div><strong>${t('草稿 {count} 项',{count:number(s.draft)})}</strong>
      <p>${t('采纳只更新本地草稿，预演后仍需确认执行。')}</p></div>
      <div class="plan-actions">
        ${batch.length ? `<button id="planAdopt" class="primary">${t('采纳已核实的 {count} 组',{count:number(batch.length)})}</button>` : ''}
        <button id="planReview" class="${batch.length?'':'primary'}" ${pendingWrites || (!s.draft && !currentConflicts.size) ? 'disabled' : ''}>${t(LIVE?'预演草稿':'核对并导出草稿')}</button>
      </div>
    </div>
    <p role="status">${esc(selectionNotice || (actions===0 && s.kept && !pending && !totalChoices ? t('当前方案没有移动或改名。') : ''))}</p>`;
  selectionNotice = '';
  $('planContent').onclick = event => {
    const b = event.target.closest('button');
    if (!b) return;
    if (b.dataset.section !== undefined) return showSection(sectionPage.rows[Number(b.dataset.section)]);
    if (b.dataset.page !== undefined) {planPage = Number(b.dataset.page); renderPlan(batch); return;}
    switch (b.id) {
      case 'detailButton': return showDetails();
      case 'planAdopt': return adopt(batchCandidates());
      case 'planReview': return $('reviewButton').click();
      case 'planConflict': return showReview();
      case 'planRisks': return showRisks(s);
      case 'spaceAdvice': return showSpaceAdvice(followUps);
      case 'planSizes': return showSizes();
      case 'planSample': return showSample(s);
      case 'planChanges': return showChanges();
      case 'preferencesButton': return showPreferences();
      case 'choicesButton': return showChoices(s.questions);
      case 'allNotes': return showRows(t('AI 整理思路'),s.notes,n=>`<p>${esc(n)}</p>`);
      case 'changeRequest': return requestChange();
    }
  };
}
function showSpaceAdvice(rows) {
  const labels = new Map([['cache','应用内清缓存'],['app','应用内迁移'],['project','项目工具清理'],['volume','跨盘归档']]);
  showRows(t('腾空间建议'), rows.sort((a,b)=>(b.sizeBytes ?? -1)-(a.sizeBytes ?? -1)), g=>{
    const advice = g.ai.spaceAdvice;
    return `<button class="locate" data-locate="${esc(g.id)}"><strong>${esc(sourceTitle(g))} · ${esc(t(labels.get(advice.kind) || '另行处理'))}</strong>
      <small>${'sizeBytes' in g ? esc(groupSize(g))+' · ' : ''}${esc(advice.note)}</small></button>`;
  },`<p>${t('这些项目在本次计划中保留原位。建议需单独核实，不会随草稿执行。')}</p>`,g=>g._hay);
}
function groupSize(g) {
  if (g.sizeBytes == null) return t('未统计');
  const n = g.sizeBytes;
  const scale = n ? Math.min(4, Math.floor(Math.log2(n)/10)) : 0;
  const value = n / 1024**scale;
  const shown = g.sizePartial ? Math.floor(value * 10)/10 : Number(value.toFixed(1));
  return (g.sizePartial ? '≥ ' : '') + shown + ' ' + ['B','KiB','MiB','GiB','TiB'][scale];
}
function showSizes() {
  const rows = groups.filter(g=>'sizeBytes' in g).sort((a,b)=>(b.sizeBytes ?? -1)-(a.sizeBytes ?? -1));
  showRows(t('按体积查看'),rows,g=>
    `<button class="locate" data-locate="${esc(g.id)}"><strong>${esc(groupSize(g))} · ${esc(sourceTitle(g))}</strong><small>${guidanceLine(g)}</small></button>`,
    `<p>${t('按已统计的文件大小降序排列。≥ 表示部分统计，受保护或超时的内容未计入。同盘移动释放 0 字节。')}</p>`,g=>g._hay);
}
function sourceTitle(g) {
  if (g.units.length === 1) return g.units[0].relative || g.name;
  return g.name + ' · ' + t('{count} 项',{count:number(g.units.length)});
}
function groupLink(g) {
  return `<button class="locate" data-locate="${esc(g.id)}"><strong>${esc(sourceTitle(g))}</strong>
    <small>${guidanceLine(g)}</small></button>`;
}
function showRows(title,rows,render,description='',filter=null) {
  openOverview(title,description + (filter ? `<div class="plan-menu"><input type="search" id="rowFilter" placeholder="${t('搜索名称或路径')}" aria-label="${t('搜索名称或路径')}"></div>` : '') + '<div id="pageRows"></div>');
  function draw(pos) {
    const q = filter && $('rowFilter').value.trim().toLocaleLowerCase();
    const list = q ? rows.filter(row=>filter(row).toLocaleLowerCase().includes(q)) : rows;
    const page = pageSlice(list,pos,16);
    $('pageRows').innerHTML = (page.rows.map(render).join('') || t('没有匹配的分组。')) + page.nav;
    $('overviewBody').scrollTop = 0;
  }
  if (filter) $('rowFilter').oninput = () => draw(0);
  $('pageRows').onclick = event => {
    const button = event.target.closest('[data-page]');
    if (button) draw(Number(button.dataset.page));
  };
  draw(0);
}
function showSection(section) {
  const {title,rows,examples,notes,suggested} = section;
  const source = r => r.u.relative || r.u.label;
  const destination = r => r.g.rename && r.dest !== KEEP ? r.g.rename.newName : label(r.dest);
  const row = r => `<button class="locate" data-locate="${esc(r.g.id)}"><span>${esc(source(r))} → ${esc(destination(r))}</span>
    <small>${t(r.saved?'草稿':'AI 建议')}</small></button>`;
  const subfolders = new Map();
  if (section.folder) for (const r of rows) {
    if (!subfolders.has(r.dest)) subfolders.set(r.dest,[]);
    subfolders.get(r.dest).push(r);
  }
  const branches = [...subfolders].sort((a,b)=>b[1].length-a[1].length);
  const showPaths = branches.length > 1 || (branches.length && label(branches[0][0]) !== title);
  const folderRows = showPaths ? branches.slice(0,5).map(([dest,items],i)=>
    `<button class="plan-row" data-branch="${i}"><strong>${esc(label(dest))}</strong>${number(items.length)} ›</button>`).join('') : '';
  const description = `<p>${t('草稿 {count} 项',{count:rows.length-suggested})} · ${t('可采纳 {count} 项',{count:suggested})}</p>
    ${noteList([...notes].slice(0,3))}
    ${showPaths ? `<h3>${t('主要目标目录')} · ${branches.length}</h3>${folderRows}` : ''}
    ${examples.size ? `<h3>${t('AI 选出的示例')}</h3>` + [...examples].slice(0,3).map(g=>`<button class="locate" data-locate="${esc(g.id)}"><strong>${esc(sourceTitle(g))}</strong><small>→ ${esc(label(recommended(g)))}</small></button>`).join('') : ''}
    <div class="plan-menu">${section.folder ? `<button class="primary" id="editStructure">${t('调整目录结构')}</button>` : ''}
      <button id="editSection">${t('修改整理要求')}</button><button id="sectionRows">${t('查看全部明细')} (${number(rows.length)})</button></div>`;
  openOverview(title,description);
  if (section.folder) $('editStructure').onclick = () => editStructure(section);
  $('overviewBody').querySelectorAll('[data-branch]').forEach(b=>b.onclick=()=>{
    const [dest,items] = branches[Number(b.dataset.branch)];
    showRows(label(dest),items,row,'',r=>[source(r),r.g.name].join('\n'));
  });
  $('editSection').onclick = () => requestChange(section);
  $('sectionRows').onclick = () => showRows(title,rows,row,'',r=>[source(r),destination(r),r.g.name].join('\n'));
}
function exampleTree(paths) {
  const tree = new Map();
  for (const path of paths) {
    let level = tree;
    for (const part of path.split('/')) {
      if (!level.has(part)) level.set(part,new Map());
      level = level.get(part);
    }
  }
  function lines(node,prefix='') {
    return [...node].map(([name,children],i)=>{
      const last = i === node.size - 1;
      return prefix + (last ? '└─ ' : '├─ ') + name +
        (children.size ? '/\n'+lines(children,prefix+(last?'   ':'│  ')) : '');
    }).join('\n');
  }
  return lines(tree);
}
function feedbackForm(options=[]) {
  const cards = options.map((option,i)=>`<label class="strategy">
    <span><input type="radio" name="strategy" value="${i}"> <strong>${esc(option.label)}</strong>
      ${option.recommended ? `<small class="recommended">${t('AI 推荐')}</small>` : ''}</span>
    ${option.reason ? `<span>${esc(option.reason)}</span>` : ''}
    ${option.preview.length ? `<pre>${esc(exampleTree(option.preview))}</pre>` : ''}
    </label>`).join('');
  return `<form id="feedbackForm">
    ${cards ? `<p>${t('目录示例仅用于比较。实际路径以正式预演为准。')}</p>
      <div class="strategies">${cards}</div>
      <label><input type="radio" name="strategy" value=""> ${t('自定义方案')}</label>` : ''}
    <label class="feedback-label">${t(cards?'补充说明或填写自己的方案':'你的整理要求')}
      <textarea id="requestText" maxlength="4000" rows="3" placeholder="${esc(t('例如，补丁跟随游戏，攻略单独归档。'))}"></textarea>
    </label>
    <small>${t('反馈仅用于本次规划。')}${t(LIVE?'反馈仅保存到本次整理目录。回到整理对话让 Agent 读取，无需复制内容。':'下载后把反馈文件交给当前整理对话中的 Agent。')}</small>
    <div class="plan-menu"><button class="primary" id="submitFeedback" type="submit">${t(LIVE?'保存反馈，交给 Agent 重新规划':'下载反馈文件')}</button>
      <button id="copyRequest" type="button">${t('复制要求')}</button></div>
    <div id="feedbackResult" role="status"></div></form>`;
}
function bindFeedback(spec, title, options=[]) {
  const form = $('feedbackForm'), field = $('requestText'), result = $('feedbackResult');
  const selected = () => {
    const value = form.querySelector('input:checked')?.value;
    return value ? Number(value) : null;
  };
  const read = () => {
    const choice = selected(), text = field.value.trim();
    if (!text && choice === null) {
      result.textContent = t('请选择一个方案或填写要求。');
      field.focus();
      return;
    }
    return {version:1,...spec,choice,text};
  };
  $('copyRequest').onclick = async () => {
    const data = read();
    if (!data) return;
    const request = [title,options[data.choice]?.label,data.text].filter(Boolean).join('\n');
    try {
      await navigator.clipboard.writeText(request);
      result.textContent = t('已复制');
    } catch {
      const output = document.createElement('textarea');
      output.readOnly = true;
      output.value = request;
      result.replaceChildren(t('已选中文字，请手动复制'),output);
      output.select();
    }
  };
  form.onsubmit = async event => {
    event.preventDefault();
    const data = read();
    if (!data) return;
    const body = JSON.stringify(data);
    if (!LIVE) {
      download('tidy-file-tree-feedback.json',body,'application/json');
      result.textContent = t('已导出反馈，草稿和文件保持不变。');
      return;
    }
    const submit = $('submitFeedback');
    submit.disabled = true;
    result.textContent = t('正在核对反馈范围…');
    try {
      const response = await fetch('feedback',{method:'POST',headers:{'Content-Type':'application/json'},body});
      if (!response.ok) throw new Error();
      const {id} = await response.json();
      if (!/^[a-f0-9]{64}$/.test(id)) throw new Error();
      DATA.pendingFeedback = true;
      if (form.isConnected) {
        form.replaceChildren();
        const notice = document.createElement('p');
        notice.setAttribute('role','status');
        notice.textContent = t('反馈已保存。回到整理对话让 Agent 读取，更新方案后刷新页面。');
        form.append(notice);
        if (data.text && data.text.length <= 240 && DATA.rootPreferences) {
          const remember = document.createElement('button');
          remember.type = 'button';
          remember.textContent = t('另存为目录偏好');
          remember.onclick = () => showPreferences(data.text);
          form.append(remember);
        }
      }
      refresh();
    } catch {
      submit.disabled = false;
      result.textContent = t('保存失败。请检查本地服务和方案是否过期，刷新前可先复制要求。');
    }
  };
}
function requestChange(section) {
  const title = section?.title || t('整个方案');
  const scope = section ? [...new Set(section.rows.map(r=>r.g.feedbackId))] : null;
  const spec = section ? {kind:'section',scope:title,groups:scope} : {kind:'plan',scope:DATA.planId};
  openOverview(t('修改整理要求'),`<h3>${esc(title)} · ${t('{count} 组',{count:scope?.length ?? groups.length})}</h3>${feedbackForm()}`);
  bindFeedback(spec,title);
  $('requestText').focus();
}
function showChoices(questions) {
  function draw(pos) {
    const {title,groups:list,topic} = questions[pos];
    const selected = list[0];
    const options = topic?.options || [];
    const multiple = list.length > 1;
    const canAssign = list.every(g=>!g.rename && !state(g).count && g.units.length && g.units.every(u=>u.source && u.sourceWitness));
    const details = multiple ? list.slice(0,3).map(g=>esc(sourceTitle(g))).join(' · ') + (list.length>3?' …':'') :
      (sourceTitle(selected) === title ? '' : esc(sourceTitle(selected)) + ' · ') + guidanceLine(selected);
    openOverview(t('需你决定')+` · ${pos+1} / ${questions.length}`,`
      <h3>${esc(title)}</h3><p>${details}</p>
      <button id="choiceDetails">${t('查看涉及的 {count} 组',{count:list.length})} ›</button>
      ${options.length ? feedbackForm(options) : ''}
      <details ${options.length ? '' : 'open'}><summary>${t('直接调整本地草稿')}</summary>
      ${canAssign ? `<div class="plan-menu"><input type="search" id="choiceSearch" placeholder="${t('搜索目标')}" aria-label="${t('搜索目标')}">
        <select id="choiceTarget" aria-label="${t('目标目录')}"></select></div>` : ''}
      <div class="plan-menu">
        <button id="choiceKeep">${t(state(selected).count ? '未安排项保持原位' : '保持原位')}</button>
        ${selected.rename?.target ? `<button id="choiceRename" class="primary">${t('确认改名')}</button>` : ''}
        ${canAssign ? `<button id="choiceApply" class="primary">${t('指定去向并加入草稿')}</button>` : ''}
      </div><p id="choiceError" role="alert"></p></details>
      ${options.length ? '' : `<details><summary>${t('填写要求，交给 Agent 重新规划')}</summary>${feedbackForm()}</details>`}
      ${pageSlice(questions,pos,1).nav}`);
    const spec = {kind:'question',scope:topic?.id || selected.feedbackId,groups:list.map(g=>g.feedbackId)};
    if (!topic && selected.reviewQuestion) Object.assign(spec,{kind:'section',scope:title});
    bindFeedback(spec,title,options);
    $('choiceDetails').onclick = () => multiple ? showRows(title,list,groupLink,'',g=>g._hay) : showDetails(selected.id);
    $('overviewBody').querySelectorAll('[data-page]').forEach(b=>b.onclick=()=>draw(Number(b.dataset.page)));
    function answer(dest) {
      if (!dest) return;
      const draft = new Map(places);
      for (const g of list) for (const k of g.keys) if (!draft.has(k) && allowedAssignment(k,dest)) draft.set(k,dest);
      const conflicts = computeConflicts(plannedActions(draft));
      if (dest !== KEEP && list.some(g=>g.units.some(u=>u.source && conflicts.has(normalizePath(u.source))))) {
        $('choiceError').textContent = t('以下动作存在来源或落点冲突，请先取消冲突的安排。');
        return;
      }
      snapshot();
      for (const [k,v] of draft) places.set(k,v);
      $('overview').close();
      selectionNotice = t('已将 {count} 组加入草稿，可撤销。文件未变动。',{count:list.length});
      save(); refresh();
    }
    $('choiceKeep').onclick = () => answer(KEEP);
    if ($('choiceRename')) $('choiceRename').onclick = () => answer(renameChoices.get(selected.keys[0]).token);
    if (canAssign) {
      const select = $('choiceTarget');
      const update = () => {
        const q = $('choiceSearch').value.trim().toLocaleLowerCase();
        select.replaceChildren(new Option(t('选择目标目录'),''));
        for (const [path,z] of targets) {
          if (path !== KEEP && z.label.toLocaleLowerCase().includes(q)) select.add(new Option(z.label,path));
          if (select.length > 60) break;
        }
        $('choiceApply').disabled = true;
      };
      update();
      $('choiceSearch').oninput = update;
      select.onchange = () => {$('choiceApply').disabled = !select.value;};
      $('choiceApply').onclick = () => answer(select.value);
    }
  }
  draw(0);
}
