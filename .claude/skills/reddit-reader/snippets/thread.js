// 讀「目前這一頁」的討論串（old.reddit.com 的 /comments/<id>/ 頁）。回傳純文字：貼文本文＋留言樹。
//   playwright-cli -s=reddit goto "https://old.reddit.com/comments/1yfk8h5/?limit=500&sort=top"
//   python reddit.py run thread.js
//
// 篩選條件接在後面（不給就用預設值），reddit.py 會在執行前把它們設成頁面上的 window.__rr：
//   python reddit.py run thread.js minScore=150 depth=1
//     minScore  低於這個分數的留言與它底下的回覆都不顯示（預設 1）
//     depth     顯示到第幾層回覆，0 = 只看頂層（預設 2）
//     top       只顯示前 N 則頂層留言，0 = 全部（預設 0）
//     max       輸出截在幾個字元，0 = 不截（預設 15000）
//     hidden    分數被隱藏的留言（顯示成 [?]）要不要列出：1 = 列、0 = 不列。
//               不給時看 minScore：沒設門檻（≤1）就列，設了門檻就不列——分數不明的留言無法判斷過不過門檻。
// 輸出不含帳號名稱。「載入更多留言」不會被展開，標頭會寫出還有幾個沒展開。
// 圖片在文字裡標成 <image N>；要看某一張：python reddit.py run image.js n=N。GIF 貼圖標成 <gif>。
async page => page.evaluate(() => {
  const wall = (document.body.innerText.slice(0, 600).match(/Prove your humanity|blocked by network security|Just a moment/i) || [null])[0];
  if (wall) return 'BLOCKED: ' + wall;
  if (!document.querySelector('form.logout')) return 'NEED_LOGIN';
  const o = Object.assign({ minScore: 1, depth: 2, top: 0, max: 15000, hidden: null }, window.__rr || {});
  const showHidden = o.hidden === null ? o.minScore <= 1 : !!o.hidden;
  // 圖片連結的文字原本都是 <image>。把這次會印出來的依序改成 <image N>，並把 N 記在連結上，image.js 靠它找圖。
  for (const a of document.querySelectorAll('a[data-rr-img]')) { a.dataset.rrImg = '0'; a.textContent = '<image>'; }
  let images = 0;
  const mark = md => {
    for (const a of md ? md.querySelectorAll('a') : []) {
      if (a.dataset.rrImg || a.innerText.trim() === '<image>') { a.dataset.rrImg = ++images; a.textContent = '<image ' + images + '>'; }
      else if (!a.dataset.rrGif && a.querySelector('img') && !a.innerText.trim()) { a.dataset.rrGif = '1'; a.append('<gif>'); }
    }
    return md;
  };
  const text =el => el ? el.innerText.replace(/ /g, ' ').replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim() : '';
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
  const body = text(mark(post.querySelector('.expando .usertext-body .md')));
  if (body) out.push(body + '\n');
  out.push("--- comments: [score] text; indentation = reply depth; (OP) = the thread's author ---");
  let skipBelow = null, shown = 0, top = 0, hiddenOut = 0;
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
    const md = entry.querySelector('.usertext-body .md');
    const low = score !== null && score < o.minScore;
    if (depth > o.depth || low) { skipBelow = depth; continue; }
    const raw = md ? md.innerText.trim() : '';
    if (!raw || raw === '[deleted]' || raw === '[removed]') continue;      // 被刪的留言不印，但底下的回覆照常看
    if (score === null && !showHidden) { skipBelow = depth; hiddenOut++; continue; }
    const txt = text(mark(md));
    const pad = '  '.repeat(depth), fl = text(entry.querySelector('.flair'));
    out.push(pad + '[' + (score === null ? '?' : score) + ']' + (entry.querySelector('a.author.submitter') ? ' (OP)' : '') + (fl ? ' {' + fl + '}' : '') + ' ' + txt.replace(/\n/g, '\n' + pad + '  '));
    shown++;
  }
  let t = out.join('\n');
  if (o.max && t.length > o.max) t = t.slice(0, o.max) + '\n\n[truncated at ' + o.max + ' of ' + t.length + ' characters; set window.__rr.max, or narrow with minScore / top / depth]';
  return head.join('\n') + '\n' + t + '\n\n# shown ' + shown + ' of ' + all.length + ' loaded comments (minScore ' + o.minScore + ', depth ' + o.depth + (o.top ? ', top ' + o.top : '') + ')' +
    (hiddenOut ? '\n# ' + hiddenOut + ' comments whose score is still hidden were left out with their replies (hidden=1 lists them as [?])' : '') +
    (images ? '\n# images are marked <image 1>' + (images > 1 ? ' to <image ' + images + '>' : '') + ' - `python reddit.py run image.js n=N` saves one as a PNG you can look at' : '');
})
