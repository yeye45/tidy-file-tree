// Embedded beside plan_view.js in startBoard(); reports existing state only.
function planRiskItems(s) {
  const items = [];
  const staleKeys = new Set(unresolvedPlaces());
  const groupsForKeys = keys => groups.filter(g => g.keys.some(k => keys.has(k)));
  const staleGroups = groupsForKeys(staleKeys);
  const staleGroupIds = new Set(staleGroups.map(g => g.id));
  const conflictGroups = s.unresolved.filter(g => g.status === 'conflict');
  const evidenceGroups = s.unresolved.filter(g => g.status !== 'conflict' && !staleGroupIds.has(g.id));
  const add = (kind, title, count, detail, action) => {
    if (count > 0) items.push({kind,title,count,detail,action});
  };
  add('path', '路径冲突', currentConflicts.size,
    '同一来源或落点存在互相冲突的安排。', 'review');
  add('stale', '过期草稿', staleGroups.length,
    '来源或依据已变化，需要重新核对并补充依据。', 'stale');
  add('ai', 'AI 意见冲突', conflictGroups.length,
    'AI 意见不一致，相关分组需交给主 Agent 裁决。', 'ai');
  add('evidence', '待补充依据', evidenceGroups.length,
    '部分项目缺少可用来源或已确认依据。', 'evidence');
  add('protected', '保护项', Array.isArray(DATA.protectedNodes) ? DATA.protectedNodes.length : 0,
    '这些项目已受保护并跳过整理。', 'protected');
  add('stage', '阶段冲突', Array.isArray(DATA.stageConflicts) ? DATA.stageConflicts.length : 0,
    '重复记录需要裁决。', 'stage');
  return {items,staleGroups,conflictGroups,evidenceGroups};
}
function riskButton(s) {
  const {items} = planRiskItems(s), count = items.length;
  return count ? `<button id="planRisks" class="plan-alert">${t('风险与异常')} · ${number(count)}</button>` : '';
}
function showRisks(s) {
  const {items,staleGroups,conflictGroups,evidenceGroups} = planRiskItems(s);
  if (!items.length) return;
  const page = pageSlice(items,0,8);
  const rows = page.rows.map((item,i)=>`<div class="plan-row">
    <strong>${t(item.title)} · ${number(item.count)}</strong>
    <small>${t(item.detail)}</small>
    <button type="button" data-risk="${i}">${t('查看并处理')} ›</button></div>`).join('');
  openOverview(t('风险与异常'), `<p>${t('以下项目来自当前草稿与整理数据。')}</p><div id="riskRows">${rows}${page.nav}</div>`);
  $('riskRows').onclick = event => {
    const b = event.target.closest('[data-risk]');
    if (!b) return;
    const item = page.rows[Number(b.dataset.risk)];
    if (!item) return;
    switch (item.action) {
      case 'review': $('overview').close(); showReview(); break;
      case 'stale': showRows(t('过期草稿'),staleGroups,groupLink,'',g=>g._hay); break;
      case 'evidence': showRows(t('待补充依据'),evidenceGroups,groupLink,'',g=>g._hay); break;
      case 'ai': showRows(t('AI 意见冲突'),conflictGroups,groupLink,'',g=>g._hay); break;
      case 'protected': $('overview').close(); $('protectedButton').click(); break;
      case 'stage': showRows(t('重复记录待裁决'),DATA.stageConflicts || [],p=>`<p>${esc(p.name)} · ${esc(p.reason)}</p>`); break;
    }
  };
}
