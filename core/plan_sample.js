// Quick, rotating spot check over real source units and their planned destinations.
let planSampleOffset = 0;
function showSample(summary) {
  const all = [];
  for (const section of summary.sections || []) {
    for (const row of section.rows || []) {
      if (!row.g.rename && row.u?.source && row.u?.sourceWitness && row.dest && allowedAssignment(row.u.key,row.dest))
        all.push({section,row});
    }
  }
  if (!all.length) {
    openOverview(t('快速抽查'),`<h3>${t('暂无可抽查的真实来源')}</h3><p>${t('需要有来源依据且已安排去向的文件。')}</p>`);
    return;
  }
  // Interleave destination queues in linear time, then rotate the sample by one item.
  const byDestination = new Map();
  for (const item of all) {
    const key = String(item.row.dest);
    if (!byDestination.has(key)) byDestination.set(key,[]);
    byDestination.get(key).push(item);
  }
  const positions = [];
  for (const bucket of byDestination.values()) bucket.forEach((item,index)=>{
    (positions[index] ||= []).push(item);
  });
  const woven = positions.flat();
  const start = planSampleOffset < woven.length ? planSampleOffset : 0;
  const sample = woven.slice(start,start+8);
  planSampleOffset = start + sample.length >= woven.length ? 0 : start + sample.length;
  const rows = sample.map(({row},i)=>`<article class="plan-box">
    <p><strong>${esc(row.u.relative || row.u.label || row.g.name)}</strong></p>
    <p>${t('来源')}<br><code style="overflow-wrap:anywhere">${esc(row.u.source)}</code></p>
    <p>${t('计划去向')}<br><strong>${esc(row.dest===KEEP ? t('保持原位') : label(row.dest))}</strong></p>
    <button data-sample-details="${i}">${t('查看依据与明细')}</button>
    ${row.g.rename ? `<p>${t('改名项暂不支持快速纠错。')}</p>` : `<div class="plan-menu"><label>${t('纠正为')} <input type="search" data-sample-search="${i}" placeholder="${t('搜索目标')}" aria-label="${t('搜索目标')}"><select data-sample-target="${i}" aria-label="${t('纠正为')}"></select></label></div>`}
    <div class="plan-menu"><button class="primary" data-sample-apply="${i}">${t('加入草稿')}</button>
    <button data-sample-feedback="${i}">${t('对此组提供反馈')}</button></div>
    </article>`).join('');
  openOverview(t('快速抽查'),`<p>${t('跨目标抽看 {count} 个真实来源，纠错只更新本地草稿，可撤销。',{count:sample.length})}</p>
    ${woven.length>8 ? `<div class="plan-menu"><button id="sampleAgain">${t('换一批')}</button></div>` : ''}${rows}`);
  sample.forEach(({row,section},i)=>{
    const select = $('overviewBody').querySelector(`[data-sample-target="${i}"]`);
    if (select) {
      const search = $('overviewBody').querySelector(`[data-sample-search="${i}"]`);
      const populate = () => {
        const query = search.value.trim().toLocaleLowerCase();
        const matches = [...targets].filter(([path,z])=>path===KEEP || (z.label || path).toLocaleLowerCase().includes(query));
        const selected = select.value || row.dest;
        select.replaceChildren();
        const chosen = matches.find(([path])=>path===selected) || [...targets].find(([path])=>path===selected);
        if (chosen) select.add(new Option(chosen[1].label || chosen[0],chosen[0]));
        for (const [path,z] of matches) {
          if (path===selected) continue;
          select.add(new Option(z.label || path,path));
          if (select.length >= 60) break;
        }
      };
      select.value = row.dest;
      populate();
      search.oninput = populate;
      select.onchange = () => select.setCustomValidity('');
    }
    $('overviewBody').querySelector(`[data-sample-details="${i}"]`).onclick = () => showDetails(row.g.id);
    if (select) $('overviewBody').querySelector(`[data-sample-apply="${i}"]`).onclick = () => {
      const dest = select.value;
      if (!allowedAssignment(row.u.key,dest)) return;
      const draft = new Map(places);
      draft.set(row.u.key,dest);
      const conflicts = dest === KEEP ? new Map() : computeConflicts(plannedActions(draft));
      if (dest !== KEEP && row.g.units.some(u=>u.source && conflicts.has(normalizePath(u.source)))) {
        select.setCustomValidity(t('此更正会产生路径冲突。')); select.reportValidity(); return;
      }
      select.setCustomValidity('');
      snapshot();
      places.set(row.u.key,dest);
      selectionNotice = t('已将所选项加入草稿，可撤销。文件未变动。');
      save(); refresh();
      $('overview').close();
    };
    $('overviewBody').querySelector(`[data-sample-feedback="${i}"]`).onclick = () => {
      const title = row.g.name || section.title;
      openOverview(t('对此组提供反馈'),`<h3>${esc(title)}</h3>${feedbackForm()}`);
      bindFeedback({kind:'section',scope:section.title,groups:[row.g.feedbackId]},title);
    };
  });
  if (woven.length>8) $('sampleAgain').onclick = () => showSample(summary);
}
