// Runs inside the page through `playwright-cli run-code --filename`. Works on poedb.tw (POE1 base pages) and poe2db.tw (POE2 class pages).
// Returns every modifier group the page shows in "Modifiers Calc" (Base Prefix / Base Suffix / Delve … / Desecrated … / Corrupted …),
// each as a list of families with their tiers. Numbers are copied from the page, nothing is computed here.
// When the page has no tables (a POE2 base page), `hints` carries what is needed to find the class page.
async page => {
  let waited = 'ok';
  try {
    // poe2db base pages never get these elements, so do not wait the full time there
    const isBase = await page.evaluate(() => location.hostname.startsWith('poe2db') && !document.getElementById('ModifiersCalc'));
    await page.waitForFunction(() => document.querySelectorAll('h5.identify-title').length > 0 && document.querySelectorAll('.mod-title').length > 0, null, { timeout: isBase ? 6000 : 25000 });
  } catch (e) { waited = 'timeout'; }
  return await page.evaluate((waited) => {
    const txt = e => (e ? e.textContent : '').replace(/\s+/g, ' ').trim();
    // poe2db puts commas between the tag badges; once the badges are gone they would trail the text
    const tidy = s => s.replace(/[\s,]+$/, '');
    // text of an element with its badges (weights, levels, tags) stripped out
    const bare = e => { const c = e.cloneNode(true); c.querySelectorAll('.badge').forEach(b => b.remove()); return tidy(txt(c)); };
    const isNum = b => /bg-(danger|secondary|success)/.test(b.className);
    const out = { waited, title: document.title, url: location.href, groups: [], hints: {} };
    if (!document.querySelector('.mod-title')) {
      // a poe2db base page: its requirement line and the links that look like item classes / mod tables
      const reqs = [...document.querySelectorAll('body *')].filter(e => /^Requires:/.test(txt(e))).sort((x, y) => txt(x).length - txt(y).length);
      out.hints.requires = reqs.length ? txt(reqs[0]) : '';
      const self = location.pathname.split('/').pop();
      out.hints.links = [...new Set([...document.querySelectorAll('a[href]')].map(a => a.getAttribute('href')))]
        .filter(h => /^[A-Z][A-Za-z_'-]+$/.test(h) && h !== self).slice(0, 15);
    }
    for (const h of document.querySelectorAll('h5.identify-title')) {
      const box = h.parentElement;
      const g = { name: txt(h), families: [] };
      for (const row of box.querySelectorAll('.mod-title')) {
        const wb = row.querySelector('.badge.bg-danger');
        const fam = {
          gengroup: row.getAttribute('data-gengroup') || '',
          weight: txt(wb), pct: wb ? (wb.getAttribute('data-bs-title') || wb.getAttribute('title') || '') : '',
          ilvl: txt(row.querySelector('.badge.bg-secondary')), ntiers: txt(row.querySelector('.badge.bg-success')),
          text: bare(row), tags: [...row.querySelectorAll('.badge')].filter(b => !isNum(b)).map(txt),
          tiers: [],
        };
        const sel = row.getAttribute('data-bs-target') || row.getAttribute('href') || '';
        const tgt = sel.startsWith('#') ? document.getElementById(sel.slice(1)) : null;
        if (tgt) {
          for (const tr of tgt.querySelectorAll('tr')) {
            const tds = [...tr.querySelectorAll('td')];
            if (tds.length < 4) continue;
            fam.tiers.push({
              tier: txt(tds[0]), name: txt(tds[1]), ilvl: txt(tds[2]), text: bare(tds[3]),
              weight: txt(tr.querySelector('.badge.bg-danger')),
              tags: [...tds[3].querySelectorAll('.badge')].filter(b => !isNum(b)).map(txt),
            });
          }
        }
        g.families.push(fam);
      }
      out.groups.push(g);
    }
    return out;
  }, waited);
}
