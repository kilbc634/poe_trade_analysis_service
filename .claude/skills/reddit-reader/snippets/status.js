// reddit.py 用來判斷視窗目前這一頁的狀態（READY / NEED_LOGIN / BLOCKED）。
// 放在檔案裡而不是當參數傳，是因為 Windows 上 playwright-cli 是 .cmd，參數裡的 | > & 會被 cmd 吃掉。
async page => page.evaluate(() => ({
  url: location.href,
  wall: (document.body.innerText.slice(0, 600).match(/Prove your humanity|blocked by network security|Just a moment|whoa there, pardner/i) || [null])[0],
  login: /^\/login/.test(location.pathname),
  loggedIn: !!document.querySelector('form.logout, #expand-user-drawer-button')
}))
