// 把「目前這一頁」討論串裡的一張圖存成 PNG，讓你用看圖的方式讀它（文字輸出裡圖片只是 <image N>）。
//   python reddit.py run thread.js minScore=150 depth=1     先跑 thread.js，圖片才有編號
//   python reddit.py run image.js n=3                       它輸出裡標成 <image 3> 的那張
//   python reddit.py run image.js                           不給 n：貼文本身的圖（標頭 # link: 是 redd.it 的圖片時）
// 做法：另開一個空白分頁，用 <img> 載入圖片、以原始大小截下來、關掉分頁；討論串那一頁不動。
// 存在專案根目錄的 .playwright-cli/reddit-image-<N|post>.png（已 gitignore，同號碼會覆蓋）。
// 開一張圖算一次換頁（同一個指令裡連開好幾張時，中間隔 6 秒）；只開看了才讀得懂留言的那幾張。只接受 redd.it 的圖片網址。
async page => {
  const r = await page.evaluate(() => {
    const n = (window.__rr || {}).n;
    if (n) {
      const a = document.querySelector('a[data-rr-img="' + n + '"]');
      return a ? { url: a.href, name: n } : { error: 'NO_SUCH_IMAGE: no <image ' + n + '> on this page. Run thread.js first - the numbers come from its last run.' };
    }
    const post = document.querySelector('#siteTable .thing.link');
    return post ? { url: post.getAttribute('data-url') || '', name: 'post' } : { error: 'NOT_A_THREAD: ' + location.href };
  });
  if (r.error) return r.error;
  // 這段在 playwright-cli 的沙箱裡跑，沒有 URL 這個全域物件，所以用字串比對主機名稱。v.redd.it 是影片。
  if (!/^https:\/\/(i|preview|external-preview)\.redd\.it\//.test(r.url)) return 'NOT_AN_IMAGE: ' + r.url + ' (only redd.it image links are opened)';
  const p = await page.context().newPage();
  try {
    // 不能直接 goto 圖片網址：redd.it 對「開成網頁」的請求會回 Reddit 的看圖頁面而不是圖（2026-12-08 實測）。
    // 所以在空白分頁放一個 <img> 去載，跟討論串頁面顯示圖片的方式一樣，拿到的是圖本身、原始大小。
    const size = await p.evaluate(src => new Promise(done => {
      const i = new Image();
      i.onload = () => done(i.naturalWidth + 'x' + i.naturalHeight);
      i.onerror = () => done(null);
      document.body.style.margin = '0';
      document.body.append(i);
      i.src = src;
    }), r.url);
    if (!size) return 'LOAD_FAILED: the browser could not load ' + r.url;
    const file = '.playwright-cli/reddit-image-' + r.name + '.png';
    await p.locator('img').screenshot({ path: file });
    return 'saved ' + file + ' (in the project root; ' + size + ' px)';
  } finally {
    await p.close();
  }
}
