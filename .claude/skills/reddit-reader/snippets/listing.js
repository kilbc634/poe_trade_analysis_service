// 讀「目前這一頁」的貼文清單（old.reddit.com 的子版頁）。回傳純文字，一則一行。
//   playwright-cli -s=reddit goto "https://old.reddit.com/r/PathOfExile2/top/?t=week&limit=25"
//   playwright-cli -s=reddit --raw run-code --filename=<本目錄>/listing.js | python3 -c "import json,sys;print(json.load(sys.stdin))"
async page => page.evaluate(() => {
  const wall = (document.body.innerText.slice(0, 600).match(/Prove your humanity|blocked by network security|Just a moment/i) || [null])[0];
  if (wall) return 'BLOCKED: ' + wall;
  if (!document.querySelector('form.logout')) return 'NEED_LOGIN';
  const when = ts => new Date(+ts).toISOString().slice(0, 16).replace('T', ' ');
  const rows = [...document.querySelectorAll('#siteTable > .thing.link')].filter(t => !t.classList.contains('promoted'));
  const lines = rows.map(t => {
    const flair = (t.querySelector('.linkflairlabel') || { innerText: '' }).innerText.trim();
    return [(t.getAttribute('data-fullname') || '').replace('t3_', ''),
      String(t.getAttribute('data-score')).padStart(5) + ' pts',
      String(t.getAttribute('data-comments-count')).padStart(5) + ' cmts',
      when(t.getAttribute('data-timestamp')),
      (t.classList.contains('stickied') ? '[pinned] ' : '') + (flair ? '[' + flair + '] ' : '') + (t.querySelector('a.title') || { innerText: '' }).innerText.trim()].join('  ');
  });
  return '# ' + location.pathname + location.search + ' - ' + rows.length + ' posts (times are UTC)\n' + lines.join('\n');
})
