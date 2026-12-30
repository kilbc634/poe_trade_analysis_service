---
name: poe-trade-query
description: Build and run Path of Exile trade searches (POE1 /trade and POE2 /trade2) — the query JSON for the search API, how the filters work (field ids, option values, stat filters), and how to drive the search UI. Use whenever the user asks to find/search/price-check items with specific conditions on the POE trade site, so you don't have to rediscover the site's usage. This file is a ROUTER: it decides which game you are on, then sends you to that game's own knowledge tree (poe1/ or poe2/) plus the shared transport layer (common/). Ships a grow-over-time knowledge base — grep it on demand per request, and append new facts the user teaches. Companion to open-poe-trade (which gets the site open & logged in).
---

# POE Trade — router

POE1 and POE2 are **two different games sharing one website**. The transport layer (Cloudflare, auth, rate limits) is common; **everything about the games is not**. This file routes you to the right tree and then gets out of the way.

## Step 0 — Determine the realm. Do this FIRST, before reading anything else.

1. Read `REALM` from `setting.py` (`poe1` or `poe2`) — this is the default answer.
2. If the user explicitly names a game, the user wins. But if that contradicts `REALM`, **say so and ask whether to switch `setting.py`** before doing bulk work — `LEAGUE` in `setting.py` is a single shared field, so a realm the user names by hand is very likely paired with the *other* game's league name (POE1 例：`Allflame`；POE2 例：`Runes of Aldur`). A wrong league usually returns **empty results, not an error.** Read the league name from `setting.py` too; the examples here go stale every league.
3. Never infer the realm from vocabulary in the request. "他提到 Spirit 所以應該是 POE2" is exactly the reasoning that produces silently-wrong answers.

## The isolation rule (no exceptions)

**The current realm's directory is the ONLY source of truth for anything game-related** — stat ids, category options, filter field names, item names, mechanics, valuation, prices, mod-text parsing.

- The other realm's directory **does not exist** for this task. Don't read it, don't grep it, don't cite it, don't diff against it.
- **No cross-game analogy, ever.** Not for a stat id, not for a currency, not for a mechanic, not even as a guess prefaced with "probably". If the current realm's tree doesn't say it, the answer is "我不知道，需要實測" — then go measure it and write it down.
- **Never reuse a stat id from memory.** Both games use the format `<group>.stat_<hash>`. A hash from the wrong game may be *silently valid* in this one and mean something else — the API won't error, it will just return the wrong items. Every id must be freshly grepped from **this realm's** `references/stats.tsv`.
  - Measured 2026-07-28 by diffing the two `references/stats.tsv`: in the `explicit` group alone **528 hashes exist in both games — 274 of them mean something different**, 254 are identical. Examples: `explicit.stat_587431675` = POE1「增加全域暴擊率」／POE2「增加暴擊率」；`stat_3556824919` = POE1 暴擊傷害加成(multiplier)／POE2 Critical Damage Bonus；`stat_1135194732` = POE1 Enchantment Modifiers／POE2 Instilled Modifiers. So carrying an id across games is roughly a coin flip between "silently wrong results" and "happens to work" — which is exactly why it can't be spot-checked by eye.
- Same-named things are assumed different until this realm's tree proves otherwise. There is deliberately no "collision list" to consult — the list would be nearly every noun in both games, and having one would imply that unlisted terms are safe to carry over. None are.

## Directory map

```
common/     realm-agnostic. Transport (Cloudflare/UA ladder), rate limits and pacing
            (rate-limits.md — mandatory, see below), realm-agnostic method (ceiling probing,
            per-slot pooling + local optimization), and the deliverable format.
            Safe to read on any realm.
poe1/       POE1 only — QUERY.md (endpoints + query schema), references/*.tsv, knowledge/
poe2/       POE2 only — QUERY.md (endpoints + query schema), references/*.tsv, knowledge/
scripts/    shared tooling (see each script's header for which realm profile is verified)
```

Every file under `poe1/` and `poe2/` opens with a banner naming its game, game version, and last-verified date. **If you are reading a file whose banner names the other game, you took a wrong turn — stop and back out.** Grep results are self-labelling too: the path contains `poe1/` or `poe2/`.

## The rate-limit rule (no exceptions)

**Before you send your first request to the trade API in a session — a script, a `curl`, or an in-page `fetch` — read [`common/rate-limits.md`](common/rate-limits.md) and follow its "必守規則" for every request after that.** This applies on either realm and however small the job looks.

- The limits are not guessable, and GGG changes them with server load — possibly in the middle of a run. Read the rules and the counters from every response's headers; never hardcode them or cache the first reading. Search and fetch each have short windows *and* 5-minute and 3-hour windows, the budget is shared by both games, and a fixed `sleep` between requests does not keep you under the long ones. A breach locks every trade endpoint for anything from a minute to an hour (the long windows carry 1800 s and 3600 s penalties), and the user's task stops with it.
- Do not pace with a fixed interval alone. Use the dynamic throttle that file specifies — after every response check every rule's state and wait when any is near its cap — keep the minimum gaps (search 2 s, fetch 0.6 s), log the rate-limit headers, and count the requests the job needs before starting.
- On a 429: stop all trade requests, wait out the full `Retry-After`, and find out which rule tripped before resuming. Never retry during the penalty and never route around it.
- The only work that skips this is work that sends nothing: composing a query JSON, or opening the results page in a browser for the user to look at.

## Reading protocol

1. Realm decided (Step 0) → read `<realm>/QUERY.md`. That's the query model, endpoints, and filter reference. Read it before building any query.
2. Consult the KB **before** building a query whenever the request involves a specific mod+slot combination, or any "how much is X worth" judgement. Grep `<realm>/knowledge/INDEX.md` and `common/INDEX.md` with keywords from the request — **try both 中文 and English terms** — and read only the files that hit. Don't preload the whole KB.
3. If the KB says a combo is impossible, tell the user instead of running a doomed search.
4. About to send requests yourself? [`common/rate-limits.md`](common/rate-limits.md) first — see "The rate-limit rule" above.
5. **Read `total` and `inexact` on every search response.** A `total` sitting at the cap (**100000** as of 2026-12-30; it was 10000 until 2026-12-27) or an `inexact: true` field means more listings matched than the server sorts, so the "cheapest" rows are **not** the cheapest on the site. Either sign alone is enough to distrust the result. This matters most when you buy or read cheapest-first — bulk-buying consumables or bases, or quoting the floor price of a whole class of item: narrow the query (usually with a price cap) until neither sign is present before trusting any price. Gear hunting that probes the ceiling narrows on its own and needs no extra step. Method: [`common/tricks.md`](common/tricks.md) → "結果筆數撞到上限時，價格排序不可信".
6. Prereqs for actually running things: **`open-poe-trade`** (gets the site open & logged in, and holds the realm→URL routing table), **`playwright-cli`** (browser mechanics).

## Writing new facts back

When the user teaches something, or you measure something worth keeping, file it by this test:

> **Would this sentence still be true if I switched games?**
> No → `<realm>/knowledge/`. Yes → `common/`.

Anything naming a stat id, filter field, currency, item, mechanic, price, or mod-text format is a **No** — game-specific — even when the surrounding method is shared. When a method is shared but its parameters aren't, split it: the skeleton goes to `common/`, the numbers and field names go to the realm dir.

When unsure, put it in the realm dir. Misfiling into `common/` contaminates the other game; misfiling into a realm dir just means writing it twice.

Then: verify any stat ids against that realm's `references/stats.tsv`, add a bilingual keyword line to the matching `INDEX.md`, and refresh the "最後驗證" date in the file's banner.
