// Editing here changes the local draft only. No directories are created by the board.
function checkedFolder(next) {
  const path = customTargetPath(next);
  return !path || next.split('/').some(p=>/^(_organize|con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)/i.test(p)) ? null : path;
}
function editStructure(section) {
  const paths = new Map();
  for (const row of section.rows) {
    const parts = label(row.dest).split('/');
    let path = '';
    for (const part of parts) {
      path = path ? path+'/'+part : part;
      const key = normalizePath(path);
      if (!paths.has(key)) paths.set(key,{path,count:0});
      paths.get(key).count++;
    }
  }
  const branches = [...paths.values()].sort((a,b)=>b.count-a.count);
  openOverview(t('调整目录结构'),`<p>${t('选择要调整的分支，输入新目录或已有目录即可改名或合并。只改变本次去向。')}</p>
    <label>${t('原分支')}<input type="search" id="branchSearch" placeholder="${t('搜索名称或路径')}"></label>
    <select id="branchPick" aria-label="${t('原分支')}"></select>
    <label>${t('目标目录')}<input type="text" maxlength="512" id="branchDest" placeholder="${t('例如，资料/教程')}"></label>
    <label><input id="flatten" type="checkbox"> ${t('合并到同一目录，去掉下级目录层次')}</label>
    <p id="branchPreview" role="status"></p>
    <div id="branchExamples"></div>
    <div class="plan-menu"><button id="branchCancel">${t('返回')}</button>
      <button id="branchApply" class="primary" disabled>${t('更新草稿')}</button></div>`);
  const pick = $('branchPick'), dest = $('branchDest'), apply = $('branchApply');
  const preview = $('branchPreview'), examples = $('branchExamples');
  let changes;
  const existing = new Map([...targets.keys()].map(p=>[normalizePath(p),p]));
  function update() {
    apply.disabled = true;
    changes = [];
    examples.replaceChildren();
    if (!pick.value) {preview.textContent = t('没有匹配的目标目录。'); return;}
    const branch = normalizePath(pick.value), depth = pick.value.split('/').length;
    const next = dest.value.trim().replace(/\\/g,'/');
    if (!checkedFolder(next)) {
      preview.textContent = t('请输入根目录内有效的相对路径。');
      return;
    }
    const flat = $('flatten').checked;
    const samples = new Map();
    let manual = 0;
    for (const row of section.rows) {
      const before = label(row.dest), path = normalizePath(before);
      if (path !== branch && !path.startsWith(branch+'/')) continue;
      const after = [next,...(flat?[]:before.split('/').slice(depth))].join('/');
      const target = customTargetPath(after);
      if (!target) {preview.textContent = t('请输入根目录内有效的相对路径。'); return;}
      const key = normalizePath(target);
      if (key === normalizePath(row.dest)) continue;
      changes.push({row,after,target:existing.get(key) || target});
      if (row.saved) manual++;
      if (samples.size < 4) samples.set(before,after);
    }
    preview.textContent = changes.length ? t('将更新 {count} 项，其中已有草稿 {saved} 项。可撤销，文件保持不变。',{count:number(changes.length),saved:number(manual)}) : t('去向没有变化。');
    examples.innerHTML = [...samples].map(([a,b])=>`<p>${esc(a)} → <strong>${esc(b)}</strong></p>`).join('');
    apply.disabled = !changes.length;
  }
  function reset() {dest.value = pick.value; update();}
  function search() {
    const q = normalizePath($('branchSearch').value.trim());
    pick.replaceChildren();
    const exact = paths.get(q);
    if (exact) pick.add(new Option(exact.path+' · '+number(exact.count),exact.path));
    for (const {path,count} of branches) {
      if (exact?.path !== path && normalizePath(path).includes(q)) pick.add(new Option(path+' · '+number(count),path));
      if (pick.length === 60) break;
    }
    reset();
  }
  $('branchSearch').oninput = search;
  pick.onchange = reset;
  dest.oninput = $('flatten').onchange = update;
  $('branchCancel').onclick = () => showSection(section);
  apply.onclick = () => {
    update();
    if (apply.disabled) return;
    const draft = new Map(places), added = new Map();
    for (const {row,after,target} of changes) {
      if (!targets.has(target)) added.set(target,after);
      draft.set(row.u.key,target);
    }
    // Validate tentative targets without registering them in the saved target list.
    for (const [path,label] of added) targets.set(path,{path,label});
    let conflicts;
    try {conflicts = computeConflicts(plannedActions(draft));}
    finally {for (const path of added.keys()) targets.delete(path);}
    if (changes.some(({row})=>conflicts.has(normalizePath(row.u.source)))) {
      preview.textContent = t('以下动作存在来源或落点冲突，请先取消冲突的安排。');
      return;
    }
    if (added.size) {
      try {if (!LIVE) localStorage.setItem(customTargetsKey,JSON.stringify([...new Set([...customTargets,...added.values()])]))}
      catch {preview.textContent = t('无法保存新目标，请检查浏览器存储。'); return;}
      for (const after of added.values()) addCustomTargetPath(after);
    }
    snapshot();
    for (const {row,target} of changes) places.set(row.u.key,target);
    selectionNotice = t('已更新 {count} 项去向，可撤销。',{count:number(changes.length)});
    $('overview').close();
    planPage = 0;
    save(); refresh();
  };
  search();
}

function showChanges() {
  const diff = DATA.comparison;
  const changed = groups.filter(g=>g.previousPlacement);
  const added = changed.filter(g=>g.previousPlacement.status==='absent').length;
  const status = {absent:'上一版未列出',pending:'待复核',boundary:'待核实边界',conflict:'AI 意见冲突',user:'需你决定',stale:'已过期'};
  function display(p) {
    if (p.status !== 'verified') return t(status[p.status] || '待复核');
    return p.keep ? t('保持原位') : p.label || t('原去向不可显示');
  }
  const before = g=>display(g.previousPlacement);
  const after = g=>display({status:g.status,keep:g.suggest.target===KEEP,label:label(g.suggest.target)});
  const desc = `<p>${t('上一版生成于 {time}。仅对比保存的方案，不含浏览器草稿。',{time:esc(diff.generated)})}</p>
    <p>${t('新增 {added} 组，去向或状态变化 {changed} 组，不再列出 {removed} 组。',{added,changed:changed.length-added,removed:diff.removed})}</p>
    <small>${t('按相同的整理单元匹配。重新分组可能同时计入新增和不再列出。')}</small>`;
  if (!changed.length) return openOverview(t('对比上一版'),desc);
  showRows(t('对比上一版'),changed,g=>`<button class="locate" data-locate="${esc(g.id)}">
    <strong>${esc(sourceTitle(g))}</strong><span>${esc(before(g))} → ${esc(after(g))}</span></button>`,
    desc,g=>[g._hay,before(g),after(g)].join('\n'));
}

function showPreferences(prefill='') {
  const {revision,notes} = DATA.rootPreferences;
  openOverview(t('目录偏好'),`<strong>${esc(DATA.root)}</strong>
    <p>${t('仅在此根目录的后续规划中提供给 Agent。不会自动重排当前方案或授权操作。')}</p>
    <label>${t('每行一条，最多 20 条，每条 240 字。删除对应行并保存即可忘记。')}
      <textarea id="preferenceNotes" rows="7"></textarea></label>
    <div class="plan-menu"><button id="savePreferences" class="primary">${t('保存到此目录')}</button></div>
    <div id="preferenceResult" role="status"></div>`);
  const input = $('preferenceNotes'), result = $('preferenceResult'), submit = $('savePreferences');
  input.value = [...notes,prefill].filter(Boolean).join('\n');
  submit.onclick = async () => {
    const next = input.value.split('\n').map(s=>s.trim()).filter(Boolean);
    if (next.length > 20 || next.some(s=>[...s].length>240) || new Set(next).size !== next.length) {
      result.textContent = t('请删除重复内容，并检查条数和长度。'); return;
    }
    submit.disabled = true;
    try {
      const response = await fetch('preferences',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision,notes:next})});
      if (!response.ok) throw new Error();
      DATA.rootPreferences = await response.json();
      if (submit.isConnected) $('overview').close();
      selectionNotice = t('已保存此目录的偏好，下次规划时生效。');
      refresh();
    } catch {
      result.textContent = t('未保存。请复制修改内容，刷新后核对最新偏好。');
      submit.disabled = false;
    }
  };
}
