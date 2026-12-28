// Embedded in the offline and live review boards. Group only by explicit paths and agent IDs.
let planPage = 0, feedbackChannel, feedbackUnsaved = false;
const pendingGroups = new Set(DATA.pendingGroups || []);
const feedbackKey = 'tidy-file-tree-feedback-v1:' + DATA.planId;
function includeRequested(ids) {
  const requested = new Set(Array.isArray(ids) ? ids : []);
  for (const g of groups) {
    if (ids === 'all' || requested.has(g.feedbackId)) pendingGroups.add(g.feedbackId);
  }
}
function restoreFeedback() {
  if (!DATA.planId) return;
  // Live reloads always use the server's current inbox. Offline requests belong
  // only to this plan in this tab. Never store a request's text or choice here.
  if (!LIVE) {
    try { includeRequested(JSON.parse(sessionStorage.getItem(feedbackKey))); } catch {}
  }
  if (typeof BroadcastChannel === 'undefined') return;
  try { feedbackChannel = new BroadcastChannel(feedbackKey); } catch { return; }
  feedbackChannel.onmessage = ({data}) => markRequested(data,true);
}
function markRequested(ids='all', remote=false) {
  const previous = pendingGroups.size;
  includeRequested(ids);
  if (remote && previous === pendingGroups.size) return;
  if (!LIVE) {
    const scope = pendingGroups.size === groups.length ? 'all' : [...pendingGroups];
    try { sessionStorage.setItem(feedbackKey,JSON.stringify(scope)); }
    catch { feedbackUnsaved = true; }
  }
  if (!remote) feedbackChannel?.postMessage(ids);
  refresh();
  if ($('overview').open) {
    if ($('listRows')) showPlanList($('listMode').value,$('listSearch').value);
    $('itemTarget')?.dispatchEvent(new Event('feedback'));
  }
}
const inPlan = () => document.body.classList.contains('summary-mode');
const number = n => n.toLocaleString(language);
function pageSlice(rows, requested, size) {
  const count = Math.ceil(rows.length / size);
  const pos = Math.max(0, Math.min(requested, count - 1));
  const nav = count < 2 ? '' : `<div class="plan-pager">
    <button data-page="${pos-1}" ${pos ? '' : 'disabled'}>${t('上一页')}</button>
    ${pos+1} / ${count}
    <button data-page="${pos+1}" ${pos+1<count ? '' : 'disabled'}>${t('下一页')}</button></div>`;
  return {pos,rows:rows.slice(pos*size,(pos+1)*size),nav};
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
    if (!needsUser(g) && unavailable && !(g.status==='verified' && pendingGroups.has(g.feedbackId))) {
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
  const followUps = groups.filter(g=>verified(g) && g.ai?.spaceAdvice && g.suggest.target===KEEP
    && g.keys.every(k=>!places.has(k) || places.get(k)===KEEP));
  const sectionPage = pageSlice(s.sections,planPage,7);
  const totalChoices = s.questions.reduce((n,q)=>n+q.groups.length,0);
  const pending = s.unresolved.length;
  const count = n => `<span class="plan-count">${number(n)}</span>`;
  const folders = sectionPage.rows.map((d,i)=>`<button class="plan-row" data-section="${i}">
    ${d.folder ? '<span class="brand-icon" aria-hidden="true"></span>' : ''}
    <strong>${esc(d.title)}</strong><span class="amount">${d.rows.length===1 ? t('1 项') : t('{count} 项',{count:number(d.rows.length)})}</span><span class="chev">›</span></button>`).join('');
  const draft = plannedActions();
  const add = batch.reduce((n,g)=>n+g.keys.length,0);
  const keep = batch.reduce((n,g)=>n+(g.suggest.target===KEEP?g.keys.length:0),0);
  const unscheduled = unitKeys.size - places.size - add;
  const headline = currentConflicts.size ? t('请先解决草稿里的路径冲突')
    : add && !keep && !places.size ? t('建议将 {count} 项移到 {folders} 个文件夹',{count:number(add),folders:number(new Set(batch.map(g=>g.suggest.target)).size)})
    : add ? t('有 {count} 项建议可以加入草稿',{count:number(add)})
    : draft.length ? t('草稿中有 {count} 项变动可以预演',{count:number(draft.length)})
    : totalChoices ? t('有 {count} 个问题可以由你决定',{count:number(s.questions.length)})
    : pending ? t('部分项目还需要核实')
    : pendingGroups.size && unscheduled ? t('已提出修改要求，等待 AI 更新方案。')
    : s.kept ? t('本次安排全部保持原位') : t('暂时没有可用的整理建议');
  const summary = [];
  if (add) {
    if (add-keep && (keep || places.size)) summary.push(t('建议移动 {count} 项',{count:number(add-keep)}));
    if (keep) summary.push(t('建议保留 {count} 项',{count:number(keep)}));
  }
  if (places.size) summary.push(t('草稿已记录 {count} 项，其中 {changes} 项会改变位置或名称',{count:number(places.size),changes:number(draft.length)}));
  if (unscheduled) summary.push(t('另有 {count} 项暂不处理',{count:number(unscheduled)}));
  const ready = !add && !draft.length && totalChoices && !currentConflicts.size;
  const choice = `<button id="choicesButton" class="${ready?'primary':'plan-choice'}">${t('查看 {n} 个问题，涉及 {groups} 组',{n:number(s.questions.length),groups:number(totalChoices)})} ›</button>`;
  const preview = draft.length ? t(DATA.manualPreview?'保存 {count} 项变动，交给 AI 预演':LIVE?'预演草稿中的 {count} 项变动':'核对并导出 {count} 项变动',{count:number(draft.length)}) : t('暂无需要预演的变动');
  const next = currentConflicts.size ? '打开冲突清单，改选重复或重叠的路径。'
    : pendingGroups.size || DATA.pendingFeedback ? (LIVE ? '回到对话让 AI 读取反馈，更新后刷新方案。' : '把反馈文件交给 AI，再打开更新后的方案。')
    : unresolvedPlaces().length ? '核对失效的草稿项，重新选择去向。'
    : add ? '先抽查建议去向，满意后加入草稿。'
    : draft.length ? (DATA.manualPreview?'系统盘需要回到对话请 AI 预演，核对后再确认执行。':LIVE?'预演后请核对新旧路径，再回到对话确认执行。':'下载方案后请交给 AI 预演，核对后再确认执行。')
    : totalChoices ? '逐个回答问题，也可以稍后再决定。'
    : pending || !groups.length ? '缺少依据时，请回到对话让 AI 补充检查。'
    : '无需执行。想更改安排时，打开「查看和修改去向」。';
  const adviceButton = followUps.length ? `<button id="spaceAdvice">${t('查看 {count} 条腾空间建议',{count:number(followUps.length)})}</button>` : '';
  const sizeButton = DATA.sizeReport ? `<button id="planSizes">${t('按体积查看')}</button>` : '';
  $('planContent').innerHTML = `
    <div class="plan-context"><div>${t(DATA.spaceGoal?'清理腾空间':'整理方案')} <span>·</span> ${t(LIVE?'本地实时服务':'离线方案')}</div>
      <button id="helpButton" class="ghost-btn" type="button" aria-haspopup="dialog">${t('使用指导')} ›</button></div>
    <div class="plan-next"><b>${t('下一步')}</b><span>${t(next)}</span></div>
    ${DATA.pendingFeedback || pendingGroups.size ? `<div class="feedback-banner" role="status">
      ${LIVE ? t('存在待处理的反馈，当前显示的是提交反馈时的方案。') : t('已导出反馈，请把文件交给当前整理对话中的 AI。')}
      ${t('批量采纳会跳过等待更新的 {count} 组。你仍可手动修改去向。',{count:number(pendingGroups.size)})}
      ${t('新要求尚未应用。请让 AI 更新方案，再核对已有草稿。')}
      ${feedbackUnsaved ? t('浏览器未保存反馈范围，刷新后请勿采纳旧建议。') : ''}
      ${LIVE ? `<button id="refreshPlan">${t('刷新方案')}</button>` : ''}</div>` : ''}
    <section class="plan-hero" aria-labelledby="planTitle">
      <ol class="plan-stage" aria-label="${esc(t('当前流程'))}"><li>${t('识别')}</li><li aria-current="step">${t('核对草稿')}</li><li>${t('预演')}</li><li>${t('确认执行')}</li></ol>
      <h2 id="planTitle">${headline}</h2>
      ${summary.length ? `<p>${summary.join(' · ')}</p>` : ''}
      ${currentConflicts.size ? `<button id="planConflict" class="plan-alert">${t('存在 {count} 处路径冲突',{count:currentConflicts.size})}</button>` : ''}
      ${unresolvedPlaces().length ? `<p class="plan-alert">${esc($('staleMetric').textContent)}</p>` : ''}
      <div class="plan-actions">
        ${add ? `<button id="planAdopt" class="primary" ${currentConflicts.size?'disabled':''}>${t('将 {count} 项加入草稿',{count:number(add)})}</button>` : ''}
        ${ready?choice:''}
        <button id="planReview" class="${!add && draft.length?'primary':''}" ${pendingWrites || !draft.length || currentConflicts.size ? 'disabled' : ''} ${!draft.length?'hidden':''}>${preview}</button>
        ${groups.length ? `<button id="planList">${t('查看和修改去向')}</button>` : ''}
      </div>
      <strong class="plan-state">${t('编辑和预演都不会移动文件')}</strong>
      <div role="status" class="plan-result">${esc(selectionNotice)}</div>
    </section>
    ${DATA.spaceGoal ? spaceOverview(followUps,sizeButton+adviceButton) : ''}
    <div class="plan-grid">
      <section class="plan-box destinations"><h3>${t('预计去向')}</h3>
        <p>${t('按顶层目录查看。草稿优先，其余显示可采纳的建议。')}</p>
        ${folders || `<p>${t('暂无已安排或可采纳的去向。')}</p>`}${sectionPage.nav}
        <div class="plan-menu">
          ${s.sections.some(d=>d.rows.some(r=>!r.g.rename && r.u.sourceWitness)) ? `<button id="planSample">${t('快速抽查')}</button>` : ''}
          ${DATA.spaceGoal?'':sizeButton+adviceButton}
          ${DATA.comparison ? `<button id="planChanges">${t('对比上一版')}</button>` : ''}
        </div>
      </section>
      <div class="plan-side">
        ${totalChoices ? `<section class="plan-box"><h3>${t('可以稍后决定')} ${count(s.questions.length)}</h3>
          <strong>${esc(s.questions[0].title)}</strong>
          <p>${t('暂时不选，未安排的项目会留在原处。')}</p>
          ${ready?'':choice}
        </section>` : ''}
        <section class="plan-box"><h3>${t('AI 整理思路')}</h3>
          ${s.notes.length ? noteList(s.notes.slice(0,3)) : `<p>${t('可以直接告诉 AI 哪些文件要放在一起或留在原处。')}</p>`}
          ${s.notes.length ? `<button class="ghost-btn" id="allNotes">${t('查看说明全文')} ›</button>` : ''}
          <div class="plan-menu"><button id="changeRequest" ${groups.length?'':'disabled'}>${t('修改整理要求')}</button>
            ${LIVE ? `<button id="preferencesButton">${t('目录偏好')} · ${DATA.rootPreferences?.notes.length || 0}</button>` : ''}</div>
        </section>
      </div>
    </div>
    <div class="plan-foot">${riskButton(s)}<button id="detailButton" class="ghost-btn">${t('高级连线编辑')} ›</button></div>`;
  selectionNotice = '';
  $('planContent').onclick = event => {
    const b = event.target.closest('button');
    if (!b) return;
    if (b.dataset.section !== undefined) return showSection(sectionPage.rows[Number(b.dataset.section)]);
    if (b.dataset.page !== undefined) {planPage = Number(b.dataset.page); renderPlan(batch); return;}
    switch (b.id) {
      case 'planList': return showPlanList();
      case 'refreshPlan': return location.reload();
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
      case 'helpButton': return showGuide();
    }
  };
}
const adviceKinds = new Map([['cache','应用内清缓存'],['app','应用内迁移'],['project','项目工具清理'],['volume','跨盘归档']]);
function spaceOverview(followUps,buttons) {
  const advice = new Set(followUps);
  const top = groups.filter(g=>g.sizeBytes!=null).sort((a,b)=>b.sizeBytes-a.sizeBytes).slice(0,3);
  return `<section class="plan-box space-card">
    <h3>${t('占用空间最大的项目')}</h3>
    <p>${t('显示已统计的文件大小。≥ 表示仅统计了一部分。同盘移动释放 0 字节。')}</p>
    ${top.map(g=>`<div class="space-line"><strong>${esc(sourceTitle(g))}</strong><b>${esc(groupSize(g))}</b>
      <span class="amount-track"><i style="width:${top[0].sizeBytes ? 100*g.sizeBytes/top[0].sizeBytes : 0}%"></i></span>
      ${advice.has(g)?`<small>${t(adviceKinds.get(g.ai.spaceAdvice.kind) || '另行处理')} · ${esc(g.ai.spaceAdvice.note)}</small>`:''}</div>`).join('') || `<p>${t('暂无体积数据，请让 AI 在允许范围内补充统计。')}</p>`}
    <div class="plan-menu">${buttons}</div>
    <small>${t('腾空间建议需单独确认。可释放空间尚未估算，本页未测量实际释放量。')}</small>
    </section>`;
}
function showSpaceAdvice(rows) {
  showRows(t('腾空间建议'), rows.sort((a,b)=>(b.sizeBytes ?? -1)-(a.sizeBytes ?? -1)), g=>{
    const advice = g.ai.spaceAdvice;
    return `<button class="locate" data-locate="${esc(g.id)}"><strong>${esc(sourceTitle(g))} · ${esc(t(adviceKinds.get(advice.kind) || '另行处理'))}</strong>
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
function showGuide() {
  $('helpMode').textContent = t(!LIVE ? '离线草稿保存在浏览器。下载反馈或动作表后，把文件交给当前对话中的 AI。'
    : DATA.manualPreview ? '系统盘方案先在本机保存动作表，再回到对话让 AI 生成预演。'
    : '实时草稿保存在本机。提交反馈后，请在当前对话中让 AI 读取并更新方案。');
  $('helpDialog').showModal();
  $('helpDialog').querySelector('.dialog-body').scrollTop = 0;
}
function feedbackScopeSummary(spec) {
  const ids = new Set(spec.groups);
  const selected = spec.kind === 'plan' ? groups : groups.filter(g => ids.has(g.feedbackId));
  const nodeNames = [...new Map(selected.map(g => [g.node.id, g.node.name || g.node.path])).values()];
  const groupNames = selected.map(g => g.name || sourceTitle(g));
  const unitNames = selected.flatMap(g => g.units.map(u => u.relative || u.label));
  // Only describe evidence already visible on this board.
  const evidenceNames = [...new Set(selected.flatMap(g => [
    ...(g.suggest.evidence || []), g.ai?.verification?.findings,
    ...(g.roundOne || []).flatMap(item => [item.probe?.unit_why, item.evidence?.reason, item.evidence?.verified_by])
  ]).filter(v => typeof v === 'string' && v.trim()))];
  const details = (label, values) => {
    const shown = values.slice(0,8).map(value => `<li>${esc(value)}</li>`).join('');
    const more = values.length > 8 ? `<li class="feedback-scope-more">${t('还有 {count} 项',{count:number(values.length-8)})}</li>` : '';
    return `<details class="feedback-scope-detail"><summary>${t('查看{label}明细',{label})} · ${number(values.length)}</summary><ul>${shown || `<li>${t('暂无明细')}</li>`}${more}</ul></details>`;
  };
  return `<section class="feedback-scope" id="feedbackScope" aria-labelledby="feedbackScopeTitle">
    <div class="scope-head"><strong id="feedbackScopeTitle">${t('本次反馈范围')}</strong>
      <button type="button" class="ghost-btn" id="scopeHelp" aria-haspopup="dialog">${t('范围怎么算？')}</button></div>
    <ul>${[[nodeNames,'节点'],[groupNames,'分组'],[unitNames,'整理单元'],[evidenceNames,'观察依据']].map(
      ([items,label])=>`<li>${t(label)} <b>${number(items.length)}</b></li>`).join('')}</ul>
    <div class="feedback-scope-details">${details(t('节点'),nodeNames)}${details(t('分组'),groupNames)}${details(t('整理单元'),unitNames)}${details(t('观察依据'),evidenceNames)}</div>
  </section>`;
}
function feedbackForm(options=[]) {
  const cards = options.map((option,i)=>`<label class="strategy">
    <span><input type="radio" name="strategy" value="${i}"> <strong>${esc(option.label)}</strong>
      ${option.recommended ? `<small class="recommended">${t('AI 推荐')}</small>` : ''}</span>
    ${option.reason ? `<span>${esc(option.reason)}</span>` : ''}
    ${option.preview.length ? `<pre>${esc(exampleTree(option.preview))}</pre>` : ''}
    </label>`).join('');
  return `<form id="feedbackForm">
    ${cards ? `<p class="info-note">${t('这里的选项只用于反馈，草稿不会改变。实际路径以预演为准。')}</p>
      <div class="strategies">${cards}</div>
      <label><input type="radio" name="strategy" value=""> ${t('自定义方案')}</label>` : ''}
    <label class="feedback-label">${t(cards?'补充说明或填写自己的方案':'你的整理要求')}
      <textarea id="requestText" maxlength="4000" rows="2" placeholder="${esc(t('例如，补丁跟随游戏，攻略单独归档。'))}"></textarea>
    </label>
    <small>${t(LIVE?'要求仅保存到本次任务，请回到对话让 AI 读取。':'下载后将要求文件交给当前对话中的 AI。')}</small>
    <div class="plan-menu"><button class="primary" id="submitFeedback" type="submit">${t(LIVE?'保存要求，回对话请 AI 重新规划':'下载要求，交给 AI 重新规划')}</button>
      <button id="copyRequest" type="button">${t('复制要求')}</button></div>
    <div id="feedbackResult" role="status"></div></form>`;
}
function bindFeedback(spec, title, options=[]) {
  const form = $('feedbackForm'), field = $('requestText'), result = $('feedbackResult');
  form.insertAdjacentHTML('afterbegin', feedbackScopeSummary(spec));
  $('scopeHelp').onclick = showGuide;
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
      markRequested(data.groups ?? 'all');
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
      markRequested(data.groups ?? 'all');
      if (form.isConnected) {
        form.replaceChildren();
        const notice = document.createElement('p');
        notice.setAttribute('role','status');
        notice.textContent = t('要求已保存，草稿未改变。回到对话让 AI 读取要求，更新方案后刷新页面。');
        form.append(notice);
        if (data.text && data.text.length <= 240 && DATA.rootPreferences) {
          const remember = document.createElement('button');
          remember.type = 'button';
          remember.textContent = t('另存为目录偏好');
          remember.onclick = () => showPreferences(data.text);
          form.append(remember);
        }
      }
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
  openOverview(t('修改整理要求'),`<h3>${esc(title)}</h3>${feedbackForm()}`);
  bindFeedback(spec,title);
  $('requestText').focus();
}
function showChoices(questions) {
  function draw(pos) {
    const {title,groups:list,topic} = questions[pos];
    const selected = list[0];
    const options = topic?.options || [];
    const spec = {kind:'question',scope:topic?.id || selected.feedbackId,groups:list.map(g=>g.feedbackId)};
    if (!topic && selected.reviewQuestion) Object.assign(spec,{kind:'section',scope:title});
    const multiple = list.length > 1;
    const canAssign = list.every(g=>!g.rename && !state(g).count && g.units.length && g.units.every(u=>u.source && u.sourceWitness));
    const details = multiple ? list.slice(0,3).map(g=>esc(sourceTitle(g))).join(' · ') + (list.length>3?' …':'') :
      (sourceTitle(selected) === title ? '' : esc(sourceTitle(selected)) + ' · ') + guidanceLine(selected);
    openOverview(t('需你决定')+` · ${pos+1} / ${questions.length}`,`
      <div class="question-line"><h3 class="question-title">${esc(title)}</h3>
        <button id="deferChoice">${t('稍后再决定')}</button></div>
      <div class="question-line"><span>${details}</span>
        <button class="ghost-btn" id="choiceDetails">${t('查看涉及的 {count} 组',{count:list.length})} ›</button></div>
      ${list.some(g=>pendingGroups.has(g.feedbackId))?`<p class="feedback-banner">${t('已提出修改要求，等待 AI 更新方案。')}</p>`:''}
      ${options.length ? feedbackForm(options) : `<p>${t('可以稍后再选，未安排的项目会留在原处。')}</p>`}
      <details ${options.length ? '' : 'open'}><summary>${t('直接调整本地草稿')}</summary>
      ${canAssign ? `<div class="plan-menu"><input type="search" id="choiceSearch" placeholder="${t('搜索目标')}" aria-label="${t('搜索目标')}">
        <select id="choiceTarget" aria-label="${t('目标目录')}"></select></div>` : ''}
      <p>${t('以下操作立即更新草稿，可撤销。')}</p><div class="plan-menu">
        <button id="choiceKeep">${t(state(selected).count ? '未安排项保持原位' : '保持原位')}</button>
        ${selected.rename?.target ? `<button id="choiceRename" class="primary">${t('确认改名')}</button>` : ''}
        ${canAssign ? `<button id="choiceApply" class="primary">${t('指定去向并加入草稿')}</button>` : ''}
      </div><p id="choiceError" role="alert"></p></details>
      ${options.length ? '' : `<details><summary>${t('填写要求，交给 Agent 重新规划')}</summary>${feedbackForm()}</details>`}
      ${pageSlice(questions,pos,1).nav}`);
    bindFeedback(spec,title,options);
    $('deferChoice').onclick = () => {
      if (pos+1<questions.length) draw(pos+1);
      else $('overview').close();
    };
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
