> ⛔ **POE2 ONLY** ｜ 遊戲版本：**POE2 0.5 "Runes of Aldur" 實測；1.0 "Conquerors of Wraeclast" 未重驗**（用到時重驗，確認後改寫日期） ｜ 最後整理：**2026-12-17**（各條事實的日期見檔內逐條標註）
> 以下欄位名、回傳格式、幣別與實測數字**只適用 POE2**。若 `REALM=poe1`，停止並改讀 `../../poe1/`。

# POE2 API field & parsing quirks (POE2 欄位名與回傳格式陷阱)

The realm-agnostic transport rules live in [`../../common/tricks.md`](../../common/tricks.md). This file holds the parts of them that are **bound to POE2's schema** — split out 2026-07-27 so they can't leak into POE1 work.

## `equipment_filters.es` (and `ar`/`ev`) is the max-quality value (防禦數值按滿品質計)

POE2 puts defence min/max filters in **`equipment_filters`**. They compare against base + local mods **+ 20% quality**, not the item's current sheet value. A search for `es >= 600` can return items currently showing ES ~500 (needs quality currency to reach 600). When reporting results, flag items whose current value is below the user's threshold.

## Fetch API mod entries are mixed string/object (詞綴回傳格式不一)

`item.explicitMods` etc. can contain plain strings **or** objects `{description, hash, mods:[{name, tier, level, magnitudes}]}`. Normalize with `typeof m === 'string' ? m : m.description`. Bonus: the object form's `tier`/`magnitudes` tells you the mod's tier and roll range — useful for judging whether a roll is near its cap without leaving the result set.

More fetch-parsing facts (2026-07):
- Mod text embeds wiki-link brackets: `+12 to [Spirit|Spirit]`, `[EnergyShield|Energy Shield]` — strip with regex `\[([^\[\]|]*\|)?([^\[\]]*)\]` → `\2` before matching.
- Crafted mods appear **inside `explicitMods`** with `flags: {crafted: true}` (hash `stat.crafted.…`), not in a separate `craftedMods` array.
- The item's current defence numbers live in `item.extended` (`es`, `ev`, `ar`) — no need to parse `properties`.
- `runeMods` starting with `Bonded:` (raw tag `[ShamanOnlyMods|Bonded]`): **Bonded is not a rune type** — the Shaman ascendancy gains extra effects from every socketed rune, and the `Bonded:` line is that extra effect. The same rune's *normal* effect appears as its own separate line (and defence-type effects are already baked into `extended.es`). Scoring rule: for non-Shaman buyers exclude only the `Bonded:` lines and count everything else as usual; the sockets are NOT wasted — they hold normally-working runes.
- **Corrupted items CAN swap runes** (user-confirmed 2026-07): corruption locks the *number* of rune sockets, not their contents. So when valuing a corrupted item, treat every rune socket as "replaceable with the best rune for the build" — a bad rune (e.g. a useless Bonded) is not dead weight, but a *missing* socket can never be added. What corruption does forbid: further crafting/modification and adding quality.

*(learned 2026-07 during a Spirit+ES chest price hunt)*

## Exalted-equivalent price cap diverges from market rate (等值價格上限的匯率偏差)

POE2's equivalent-mode base currency is **exalted**. Observed 2026-07 (Runes of Aldur): a `max: 17000` cap let through items priced up to 52 div → internal rate ≤ ~327 ex/div (an upper bound only; bisect the cap if a precise value ever matters), while the true traded rate was ~710 ex/div. **So the equivalent-mode cap can be off by more than 2×.**

Mechanism and the general rule: [`../../common/tricks.md`](../../common/tricks.md) → "The price cap's equivalent mode". Real POE2 rates: [`exchange-rates.md`](exchange-rates.md).

## Search result window: 100 hashes (POE2 verified)

A POE2 search response stores up to **100** result hashes; `[40:100]` is the pricier tranche for deep-fetching. Fetch batches cap at **10** hashes per call. (Method: `../../common/tricks.md` → "Deep-fetch a search's price ladder".)

## Listing your own items to verify purchases (用自己的帳號核對採購，2026-12-17 Conquerors of Wraeclast)

Method and when to use it: [`../../common/purchase-verification.md`](../../common/purchase-verification.md). POE2 specifics measured 2026-12-17:

- Query: `{"query": {"status": {"option": "any"}, "filters": {"trade_filters": {"filters": {"account": {"input": "<名稱>#<四位數>"}}}}}, "sort": {"price": "asc"}}` — no category or name needed; 13 listings came back from one search plus two fetches.
- A stash tab priced as a whole shows up per item as `listing.price = {"type": "~price", "amount": 999, "currency": "divine"}`, and `listing.stash.name` is the tab's note text (`"~price 999 divine"`). That is how the bought items were told apart from 2 unrelated `~b/o 1 chaos` items in another tab.
- Crafting progress is readable from the fetch result: `sockets` (count), `socketedItems[].typeLine` (which runes), `runeMods`, Quality in `properties`, crafted/essence mods among `explicitMods`. An anoint, when present, comes back in `enchantMods` (not observed on this run: the amulet had none yet, and the check correctly reported it as missing).

## Pseudo totals include rune mods — use explicit ids when runes must not count (2026-12-21, 1.0)

`pseudo.pseudo_total_life` / `pseudo_total_elemental_resistance` add up **rune mods as well as explicit mods** (measured: a Bound Cuffs with explicit `+135 to maximum Life` plus a `+75 to maximum Life` rune matched `pseudo_total_life ≥ 140`). On armour a Greater Body Rune is +75 life and a Greater Storm/Glacial/Desert Rune is +18% res, so a pseudo filter lets through many items that only qualify because of their runes. In one run, 46 of 80 uncorrupted gloves returned by a pseudo-filtered search failed the explicit-only check.

When the user wants the stat **without runes** (their sockets are spoken for):
- life: `explicit.stat_3299347043` (`# to maximum Life`). Both the single life mod and the hybrid life mod use this id, and they sum.
- total elemental res: a `weight2` group `{"type":"weight2","value":{"min":80},"filters":[fire, cold, lightning explicit ids with "value":{"weight":1}]}` (ids `explicit.stat_3372524247` / `_4220027924` / `_1671376347`). This leaves out "+#% to X and Chaos Resistances" dual lines, so it undercounts a little. It never overcounts.
- Verified: gloves, explicit life ≥ 140 + that weight group ≥ 80 → 100/100 fetched items passed a local parse of `explicitMods`.

## Gold fee: `listing.fee` (2026-12-22, 1.0)

Each fetched listing carries `listing.fee`, the gold the buyer pays on top of the price; it never goes to the seller. Measured:
- **It does not depend on the asking price.** Every listing of the same unique has the same fee, whether priced at 1 chaos or 10 div, and whatever its item level.
- **For normal items it rises with item level.** Normal Breach Tablet: ilvl 66 → 730, 70 → 780, 75 → 840, 80 → 880, 81 → 885.
- **Unique tablets fall into just two fee values.**
  - 7,603: Wraeclast Besieged, Clear Skies, Freedom of Faith, Cruel Hegemony, Season of the Hunt, Mastered Domain.
  - 14,707: Unforeseen Consequences, The Grand Project, Visions of Paradise.
- **Only compare uniques from the general drop pool.** Boss-only uniques carry fees that are out of line with how common they are on the market (user correction 2026-12-22; sources from poe2wiki):
  - Darkness Enthroned (drops only from Vessel of Kulemak): 21,124, while priced at 1 ex.
  - Ingenuity (drops only from The King in the Mists): 13,557.
- **Within the general pool the fee follows rarity.**
  - Belts: Mageblood 20,136 > Headhunter 19,593 >> Meginord's Girdle 6,366 > Midnight Braid 4,945.
  - Unique tablets: the 14,707 tier is also where The Grand Project and Visions of Paradise sit, and both were rare in player chancing data.
  - Too few points to pin down the curve. poe2wiki `Asynchronous trading` quotes GGG: the fee is "a multiplier per level of what the shop prices are". The wiki adds that it depends on rarity tier, drop level and other factors; the formula is unknown. So the fee can rank items by rarity, but it cannot be converted into drop odds.

## Liveness: a fetched listing that has sold carries `"gone": true` (2026-12-25, 1.0)

- A fetch by id still returns sold or delisted listings, with `item` and `listing.price` intact. The only difference is an extra top-level key **`gone: true`** on that result entry. Checking for a non-empty `listing.price` is not a liveness test — 50 pooled ids all passed it while several of them were already sold.
- This makes re-validating a pool cheap: batch the ids ten at a time through fetch and drop the ones with `gone`. It spends the fetch budget, not the search budget, which is the scarcer of the two; the limits and how to pace against them are in [`../../common/rate-limits.md`](../../common/rate-limits.md).
- Turnover measured over about one hour on 2026-12-25 (Conquerors of Wraeclast, cheapest-first pools): 45 of 197 two-handed swords and rings were gone, against 30 of 440 body armours, helmets, gloves, amulets and belts. Re-validate right before choosing, and again right before delivering.
- The seller-filtered search for the purchase link then needs only one call per chosen item, with every condition given up front instead of narrowing in stages. The combination that put all 18 items tried (rare weapons, armour, rings, amulets, belts) at 1 to 5 results on the first search:
  - `query.type` = the item's base type (`item.baseType`)
  - `filters.trade_filters.filters.account.input` = `listing.account.name`, discriminator included
  - `filters.type_filters.filters.ilvl` with `min` = `max` = `item.ilvl` (plus `rarity: nonunique`)
  - `filters.equipment_filters.filters.pdps.min` or `.ar.min` = the value in `item.extended` minus 1, for weapons and armour; jewellery needs nothing more
  - The listing's id in `result` confirms it is the right one; the same response is the link (`.../trade2/search/poe2/<league>/<id>`).

## Socket-bound augments: not every socket is yours to refill (2026-12-25, 1.0)

"Runes can be swapped" holds for ordinary runes only. Some named augments are **socket-bound** (插槽綁定): once socketed they can never be replaced, so that socket is gone for planning. Read `item.socketedItems` before assuming a socket is free.

- **Astrid's Creativity** — "All Equipment: Can have 1 additional Crafted Modifier". Socket-bound (user-taught 2026-12-25). A two-socket sword carrying it has one socket left for a damage rune, so count 18% from a Greater Iron Rune, not 36%. 6 of 10 direct-buy two-handed swords with `+3 to Level of all Attack Skills` sampled that day had it.
- **Cadigan's Epiphany** — "Gloves: Destroys all Augment Sockets on the item to create a Jewel Socket". The item's `sockets` then reads `[{type: rune}, {type: jewel}]`: the rune entry is the Epiphany itself, and the jewel socket is empty unless a second socketed item is listed. No rune can go in; a jewel can.
- **`Limited to: 1` is a character-wide limit, not just a marker** (user-taught 2026-12-25): only one item carrying that augment can be equipped at a time. Two swords that each hold Astrid's Creativity cannot be dual-wielded — the user bought such a pair from a list that had not checked this and could wear only one. When choosing several items, treat every `Limited to` augment as "at most one across the whole set".
- To search for items **without** such an augment, put its rune stat in a `not` stat group: `rune.stat_1963398329` (Can have # additional Crafted Modifier) excluded cleanly on 2026-12-25 — 59 of 59 swords fetched had two free sockets.
- How to spot them in the fetch result: both have `Limited to: 1` among the socketed item's `properties`; ordinary runes do not. **Do not rely on `descrText`** — Astrid's Creativity's says it "can be replaced by other Augment", which contradicts the in-game socket-bound tag.
- The item-level `runeMods` list is the combined effect of everything socketed (it showed "Can have 1 additional Crafted Modifier" and "Destroys all Augment Sockets…"), so an unfamiliar line among an item's rune mods is the cue to look at `socketedItems`.
- Other things appear in `socketedItems` too: a skill granted by the item (a belt's "Purity of Fire", an amulet's "Unleash") is listed there with skill properties, not as an augment.
- **"Grants Skill: X" mods carry no level in the mod text** — the level is the `Level` property of the matching `socketedItems` entry. When turning a listing into Path of Building item text, write it as `Grants Skill: Level N X`; without the level PoB assumes level 1. Measured 2026-12-25 with a belt's `Grants Skill: Purity of Fire`: PoB gave +22% fire resistance at the assumed level 1 and +28% at level 7, reserving no Spirit either way. The user bought one and confirmed in game: a level 7 Purity of Fire aura, +28% fire resistance, always on, no Spirit cost — so for valuation it is a fire-resistance mod.

