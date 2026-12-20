"""Common navigation for reports served by one local progress session."""

_STYLE = """
.report-nav{display:flex;align-items:center;gap:3px;flex-wrap:wrap;font:600 13px/1.45 system-ui,"Microsoft YaHei",sans-serif}
.report-nav a{color:var(--muted);text-decoration:none;padding:6px 10px;border-radius:7px;white-space:nowrap}
.report-nav a:hover,.report-nav a[aria-current]{color:var(--accent);background:var(--accent-soft)}
.report-nav a:focus-visible{outline:2px solid var(--accent)}
@media(max-width:740px){.report-nav a{font-size:12px;padding:5px 6px}}
"""
_SYNC = """
  for (const link of document.querySelectorAll('.report-nav a')) {
    const locale = document.documentElement.lang;
    const [path, fragment] = link.dataset.url.split('#');
    link.textContent = locale === 'en' ? link.dataset.en : link.dataset.zh;
    link.href = path ? path + '?lang=' + locale + (fragment ? '#' + fragment : '') : link.dataset.url;
  }
"""
_LINKS = (
    ('overview', './', '概览', 'Overview'),
    ('folders', './#folders', '目录浏览', 'Folders'),
    ('workbench', 'workbench', '整理方案', 'Plan'),
    ('history', 'history', '执行历史', 'History'),
)


def with_navigation(template, current=None):
    """Expand trusted markup before the caller interpolates any report data."""
    template = template.replace('/*REPORT_LANGUAGE*/', _SYNC if current else '')
    if not current:
        return template.replace('<!--REPORT_NAV-->', '')
    links = []
    for page, href, zh, en in _LINKS:
        attrs = ' aria-current="page"' if current == page else ''
        if page == 'workbench' and current == 'overview':
            attrs += ' id="openWorkbench" target="_blank" rel="noopener" hidden'
        if current == 'overview' and page in ('overview', 'folders'):
            href = '#folders' if page == 'folders' else '#'
        links.append(f'<a href="{href}" data-url="{href}" data-zh="{zh}" data-en="{en}"{attrs}>{zh}</a>')
    nav = '<nav class="report-nav">' + ''.join(links) + '</nav>'
    return template.replace('</style>', _STYLE + '</style>', 1).replace('<!--REPORT_NAV-->', nav)
