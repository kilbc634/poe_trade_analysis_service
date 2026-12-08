// 讀「目前這一頁」的討論串（old.reddit.com 的 /comments/<id>/ 頁）。回傳純文字：貼文本文＋留言樹。
//   playwright-cli -s=reddit goto "https://old.reddit.com/comments/1yfk8h5/?limit=500&sort=top"
//   playwright-cli -s=reddit --raw run-code --filename=<本目錄>/thread.js | python3 -c "import json,sys;print(json.load(sys.stdin))"
//
// 篩選條件可在執行前設在頁面上（不設就用預設值；換頁後要重設）：
//   playwright-cli -s=reddit eval "() => { window.__rr = { minScore: 150, depth: 1, top: 0, max: 15000 } }"
//     minScore  低於這個分數的留言與它底下的回覆都不顯示（預設 1）
//     depth     顯示到第幾層回覆，0 = 只看頂層（預設 2）
//     top       只顯示前 N 則頂層留言，0 = 全部（預設 0）
//     max       輸出截在幾個字元，0 = 不截（預設 15000）
// 輸出不含帳號名稱。「載入更多留言」不會被展開，標頭會寫出還有幾個沒展開。
async page => page.evaluate(() => {
  const wall = (document.body.innerText.slice(0, 600).match(/Prove your humanity|blocked by network security|Just a moment/i) || [null])[0];
  if (wall) return 'BLOCKED: ' + wall;
  if (!document.querySelector('form.logout')) return 'NEED_LOGIN';
  const o = Object.assign({ minScore: 1, depth: 2, top: 0, max: 15000 }, window.__rr || {});
  const text = el => el ? el.innerText.replace(/ /g, ' ').replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim() : '';
  const post = document.querySelector('#siteTable .thing.link');
  if (!post) return 'NOT_A_THREAD: ' + location.href;
  const flair = text(post.querySelector('.linkflairlabel'));
  const all = [...document.querySelectorAll('.commentarea .thing.comment')];
  const more = document.querySelectorAll('.commentarea .morecomments').length;
  const head = ['# ' + (flair ? '[' + flair + '] ' : '') + text(post.querySelector('a.title')),
    '# https://www.reddit.com' + post.getAttribute('data-permalink'),
    '# ' + post.getAttribute('data-score') + ' pts | ' + post.getAttribute('data-comments-count') + ' comments in total | posted ' +
      new Date(+post.getAttribute('data-timestamp')).toISOString().slice(0, 16).replace('T', ' ') + ' UTC | loaded ' + all.length +
      (more ? ' | ' + more + ' collapsed "load more" stubs NOT expanded' : '')];
  if (!post.classList.contains('self') && post.getAttribute('data-url')) head.push('# link: ' + post.getAttribute('data-url'));
  const out = [];
  const body = text(post.querySelector('.expando .usertext-body .md'));
  if (body) out.push(body + '\n');
  out.push("--- comments: [score] text; indentation = reply depth; (OP) = the thread's author ---");
  let skipBelow = null, shown = 0, top = 0;
  for (const c of all) {
    let depth = 0, p = c.parentElement;
    while (p && !p.classList.contains('commentarea')) { if (p.classList.contains('comment')) depth++; p = p.parentElement; }
    if (skipBelow !== null && depth > skipBelow) continue;
    skipBelow = null;
    if (depth === 0) { top++; if (o.top && top > o.top) break; }
    const entry = c.querySelector(':scope > .entry');
    if (!entry) continue;
    const sc = entry.querySelector('.score.unvoted');
    const m = sc ? (sc.getAttribute('title') || sc.innerText).match(/-?[\d,]+/) : null;
    const score = m ? parseInt(m[0].replace(/,/g, ''), 10) : null;
    const txt = text(entry.querySelector('.usertext-body .md'));
    const low = score !== null && score < o.minScore;
    if (depth > o.depth || low) { skipBelow = depth; continue; }
    if (!txt || txt === '[deleted]' || txt === '[removed]') continue;
    const pad = '  '.repeat(depth), fl = text(entry.querySelector('.flair'));
    out.push(pad + '[' + (score === null ? '?' : score) + ']' + (entry.querySelector('a.author.submitter') ? ' (OP)' : '') + (fl ? ' {' + fl + '}' : '') + ' ' + txt.replace(/\n/g, '\n' + pad + '  '));
    shown++;
  }
  let t = out.join('\n');
  if (o.max && t.length > o.max) t = t.slice(0, o.max) + '\n\n[truncated at ' + o.max + ' of ' + t.length + ' characters; set window.__rr.max, or narrow with minScore / top / depth]';
  return head.join('\n') + '\n' + t + '\n\n# shown ' + shown + ' of ' + all.length + ' loaded comments (minScore ' + o.minScore + ', depth ' + o.depth + (o.top ? ', top ' + o.top : '') + ')';
})
