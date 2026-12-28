// One row per source unit. Reuse the board's draft, witnesses, undo and conflict checks.
function planItems(batch) {
  const eligible = new Set(batch);
  return groups.flatMap(g => (g.units.length ? g.units : [{key:g.id,label:g.name}]).map(u => {
    const saved = places.get(u.key);
    const dest = saved || (eligible.has(g) && recommended(g));
    const name = u.relative || u.label || g.name;
    const location = !dest ? t('暂不处理') : g.rename && dest !== KEEP ? g.rename.newName : label(dest);
    return {g,u,saved,dest,name,location};
  }));
}
function showPlanList(filter='all', query='', position=0, notice='') {
  const items = planItems(batchCandidates());
  const modes = [['all','全部项目'],['suggest','可加入草稿'],['draft','已加入草稿'],['pending','暂不处理']];
  const mode = r => r.saved ? 'draft' : r.dest ? 'suggest' : 'pending';
  openOverview(t('查看和修改去向'),`<p>${t('修改只影响本地草稿。未安排的项目留在原处。')}</p>
    <div class="plan-menu"><input type="search" id="listSearch" placeholder="${t('搜索名称或路径')}" aria-label="${t('搜索名称或路径')}">
    <select id="listMode" aria-label="${t('筛选项目')}">${modes.map(([k,v])=>`<option value="${k}">${t(v)} · ${number(k==='all'?items.length:items.filter(r=>mode(r)===k).length)}</option>`).join('')}</select></div>
    <p role="status" id="listNotice">${esc(notice)}</p><div id="listRows"></div>`);
  const search = $('listSearch'), select = $('listMode'), rows = $('listRows');
  select.value = filter;
  search.value = query;
  function draw(pos) {
    const q = search.value.trim().toLocaleLowerCase();
    const matches = items.filter(r => (select.value==='all' || mode(r)===select.value)
      && (!q || [r.name,r.location,r.g.name,r.u.source].join('\n').toLocaleLowerCase().includes(q)));
    const page = pageSlice(matches,pos,16);
    rows.innerHTML = (page.rows.map((r,i)=>`<div class="simple-row">
      <strong>${esc(r.name)}${r.g.name!==r.name?`<small>${esc(r.g.name)}</small>`:''}
        ${pendingGroups.has(r.g.feedbackId)?`<small>${t('已提出修改要求，等待 AI 更新方案。')}</small>`:''}</strong>
      <span>${esc(r.location)}<small>${t(r.saved?'草稿':r.dest?'AI 建议':'留在原处')}</small></span>
      <button data-edit-row="${i}">${t('修改')}</button></div>`).join('') || t('没有匹配的项目。')) + page.nav;
    $('overviewBody').scrollTop = 0;
    rows.onclick = e => {
      const b = e.target.closest('button');
      if (!b) return;
      if (b.dataset.page !== undefined) return draw(Number(b.dataset.page));
      const row = page.rows[Number(b.dataset.editRow)];
      if (row) editItem(row,msg=>showPlanList(select.value,search.value,page.pos,msg));
    };
  }
  search.oninput = select.onchange = () => draw(0);
  draw(position);
}
function editItem({g,u,saved,dest,name,location}, back) {
  const movable = !!(u.source && u.sourceWitness && !g.rename);
  const renaming = g.rename && renameChoices.get(u.key)?.token;
  openOverview(t('修改去向'),`<button class="ghost-btn" id="listBack">‹ ${t('返回列表')}</button>
    <h3>${esc(name)}</h3><p>${esc(u.source || name)}</p><p id="itemGuidance">${guidanceLine(g)}</p>
    <p>${t(saved?'当前草稿':'当前安排')} · <strong id="itemLocation">${esc(location)}</strong></p>
    <p>${t('只修改这一项。需要 AI 重新判断时，反馈会包含所在分组。')}</p>
    ${movable ? `<div class="plan-menu"><input type="search" id="itemSearch" aria-label="${t('搜索目标')}" placeholder="${t('搜索目标')}">
      <select id="itemTarget" aria-label="${t('目标目录')}"></select></div>
      <label id="itemNewBox" hidden>${t('新目录相对路径')} <input id="itemNew" maxlength="512" placeholder="${t('例如，资料/教程')}"></label>` : ''}
    <p role="alert" id="itemError"></p>
    <div class="plan-menu"><button id="itemKeep">${t('保持原位')}</button>
      ${movable || renaming ? `<button id="itemApply" class="primary">${t(renaming?'确认改名':'更新草稿')}</button>` : ''}
      ${saved ? `<button id="itemUnset">${t('撤销这项安排')}</button>` : ''}</div>
    <details><summary>${t('请 AI 重新考虑这一组')}</summary>${feedbackForm()}</details>`);
  bindFeedback({kind:'section',scope:g.name.slice(0,240) || 'group',groups:[g.feedbackId]},g.name);
  $('listBack').onclick = () => back();
  const select = $('itemTarget');
  if (movable) {
    const populate = () => {
      const q = $('itemSearch').value.trim().toLocaleLowerCase();
      select.replaceChildren(new Option(t('选择目标目录'),''),new Option(t('新建目录…'),'@new'));
      if (dest && dest!==KEEP && !q) select.add(new Option(label(dest),dest));
      for (const [path,z] of targets) {
        if (path!==KEEP && (q || path!==dest) && z.label.toLocaleLowerCase().includes(q)) select.add(new Option(z.label,path));
        if (select.length >= 62) break;
      }
      select.value = !q && dest && dest!==KEEP ? dest : '';
      select.onchange();
    };
    select.onchange = () => {
      $('itemNewBox').hidden = select.value!=='@new';
      $('itemApply').disabled = !select.value;
    };
    $('itemSearch').oninput = populate;
    select.addEventListener('feedback', () => {
      if (!pendingGroups.has(g.feedbackId)) return;
      $('itemGuidance').innerHTML = guidanceLine(g);
      if (saved || !dest) return;
      // Do not leave the superseded suggestion preselected in an open editor.
      if (select.value === dest) { select.value = ''; select.onchange(); }
      dest = null;
      $('itemLocation').textContent = t('暂不处理');
    });
    populate();
  }
  function commit(target) {
    const error = $('itemError');
    let addition;
    if (target==='@new') {
      const next = $('itemNew').value.trim().replace(/\\/g,'/');
      const path = checkedFolder(next);
      if (!path) {error.textContent=t('请输入根目录内有效的相对路径。'); return;}
      target = [...targets.keys()].find(p=>normalizePath(p)===normalizePath(path)) || path;
      if (!targets.has(target)) addition = next;
    }
    if (target && target!==KEEP) {
      if (!u.source || !u.sourceWitness) return;
      const draft = new Map(places).set(u.key,target);
      if (addition) targets.set(target,{path:target,label:addition});
      let conflict;
      try {conflict = !allowedAssignment(u.key,target) || computeConflicts(plannedActions(draft)).has(normalizePath(u.source));}
      finally {if (addition) targets.delete(target);}
      if (conflict) {error.textContent=t('此更正会产生路径冲突。'); return;}
      if (addition) {
        try {if (!LIVE) localStorage.setItem(customTargetsKey,JSON.stringify([...customTargets,addition]));}
        catch {error.textContent=t('无法保存新目录，请检查浏览器存储设置。'); return;}
        addCustomTargetPath(addition);
      }
    }
    if (saved!==target) {
      snapshot();
      if (target) places.set(u.key,target); else places.delete(u.key);
      save(); refresh();
    }
    back(t('草稿已更新，文件未变动。'));
  }
  $('itemKeep').onclick = () => commit(KEEP);
  if (saved) $('itemUnset').onclick = () => commit(undefined);
  if ($('itemApply')) $('itemApply').onclick = () => commit(renaming || select.value);
}
