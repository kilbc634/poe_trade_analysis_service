// 讀「目前這一頁」的搜尋結果（old.reddit.com 的子版內搜尋）。回傳純文字，一則一行。
//   playwright-cli -s=reddit goto "https://old.reddit.com/r/PathOfExile2/search?q=Master+at+Arms&restrict_sr=on&sort=new&t=all"
//   playwright-cli -s=reddit --raw run-code --filename=<本目錄>/search.js | python3 -c "import json,sys;print(json.load(sys.stdin))"
async page => page.evaluate(() => {
  const wall = (document.body.innerText.slice(0, 600).match(/Prove your humanity|blocked by network security|Just a moment/i) || [null])[0];
  if (wall) return 'BLOCKED: ' + wall;
  if (!document.querySelector('form.logout')) return 'NEED_LOGIN';
  const num = el => ((el || { innerText: '' }).innerText.match(/[\d,]+/) || ['?'])[0];
  const rows = [...document.querySelectorAll('.search-result-link')];
  const lines = rows.map(r => {
    const a = r.querySelector('a.search-title'), t = r.querySelector('.search-time time');
    const m = a ? a.getAttribute('href').match(/comments\/([a-z0-9]+)/) : null;
    const flair = (r.querySelector('.linkflairlabel') || { innerText: '' }).innerText.trim();
    return [m ? m[1] : '?', num(r.querySelector('.search-score')).padStart(5) + ' pts', num(r.querySelector('.search-comments')).padStart(5) + ' cmts',
      t ? (t.getAttribute('datetime') || '').slice(0, 16).replace('T', ' ') : '', (flair ? '[' + flair + '] ' : '') + (a ? a.innerText.trim() : '')].join('  ');
  });
  return '# ' + location.pathname + location.search + ' - ' + rows.length + ' results (times are UTC)\n' + lines.join('\n');
})
