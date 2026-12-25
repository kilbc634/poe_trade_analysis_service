> ⛔ **POE2 ONLY** ｜ 遊戲版本：**POE2 0.5 "Runes of Aldur" 實測；1.0 "Conquerors of Wraeclast" 未重驗**（用到時重驗，確認後改寫日期） ｜ 最後整理：**2026-07-27**（各條事實的日期見檔內逐條標註）
> ES/EB/MOM 計算式、符文、觸媒品質、屬性換算**只適用 POE2**。POE1 有同名但不同效果的機制，
> 一律不得沿用。若 `REALM=poe1`，停止並改讀 `../../poe1/`。

# Item & build mechanics that drive valuation (裝備數值機制與估值)

Game-mechanic facts (user-taught) that change how listings should be scored. Consult when ranking/comparing items, not just querying.

## Item ES total formula (裝備ES計算式，user-confirmed 2026-07)

```
ES總值 = (基底ES × 品質倍率(Q20=1.2) + "+# to maximum Energy Shield" 詞綴)
       × (1 + Σ "n% increased Energy Shield" 詞綴 + Σ "n% increased ES" 符文)
```

Implications:
- `%increased ES` runes multiply in the **final zone** → a "20% increased ES" rune usually beats a "+50 maximum Mana" rune on any decent-ES piece.
- Sellers of high-ES gear usually **pre-socket 20% ES runes** to make the listing look good — so `extended.es` on listings is typically already rune-optimized; only an item with genuinely *empty* sockets has hidden upside via rune insertion. (A `Bonded:` line does NOT mean a wasted socket — it's the Shaman-ascendancy bonus effect of a normally-working rune; see [api-quirks.md](api-quirks.md).)
- **Corrupted = quality locked.** A currency exists that re-rolls quality on corrupted gear but it randomly raises/lowers and can destroy the item — treat listed ES on corrupted items as final. (Rune contents remain swappable; socket *count* is locked — see [api-quirks.md](api-quirks.md).)

## MOM/EB mana valuation (user-confirmed 2026-07)

- **EB (Eldritch Battery)** converts ALL flat max ES (each item's final ES from the formula above) into flat max mana **first**; the summed flat mana is then scaled by "%increased maximum Mana". Tree "%increased maximum ES" nodes are **dead** after EB — they would scale flat ES, which was already converted away.
- Therefore for EB builds: **1 gear-ES = 1 mana, exactly** — no weighting needed either way.
- **+Intelligence = +2 max mana** (inherent). Str/Dex/all-attributes count the same ×2 in practice: the tree has many "+5 attribute (choose one)" nodes on mandatory paths, so players rebalance gear attributes into Int freely. (Note: on pure-ES armour bases only Int actually rolls — see slots.md; the ×2-any-attribute rule matters on amulets/rings/belts.)
- Useful armour runes for ES/mana builds: `+50 to maximum Mana`, `20% increased Energy Shield` (usually the better pick per the formula), and helmet-only `3% increased maximum Mana`.
- Scoring formula used successfully for gear comparison: `mana_eq = ES + flat_mana + 2×(int+str+dex+all_attr) + 35×(%incmana)`; "Life" mods are worthless to MOM/EB.
- **"#% increased maximum Mana" basis = ~3500 total mana, so 1% ≈ 35 mana_eq** (user-corrected 2026-07-11 after completing the six-piece buy: the finished character's base mana pool landed near 3500, not the earlier rough 4000 guess — the old 40/1% factor overvalued %incmana by ~14%). Combos scored before 2026-07-11 (incl. all market.md anchors) used the 40/1% basis; don't compare their mana_eq numbers 1:1 against new runs.
- **Rings ×2 + belt are the pressure valves** (user 2026-07): those slots have no ES concern — they carry flat mana + resistances, and they're simple/cheap. Common practice: shift resistance requirements onto rings/belt to free the helm/chest affix budget for pure ES. So a full-outfit optimization should ideally solve helm/chest/boots/rings/belt **jointly** — a 3-piece solve that forces all res onto helm/chest is over-constrained.
- **Quality (Mana Modifiers) catalysts are RING-ONLY — belts CANNOT take quality** (user-corrected 2026-07-08 after a run scored belts as catalyzable). Belt mana mods: always take the displayed value as-is.
- **Ring quality valuation — the user's full 3-case rule (2026-07-09).** The buyer re-catalysts every viable ring to +20% mana quality, so score accordingly. No adjustment when: corrupted (locked), or mana quality already ≥20% (special crafts exceed the base-20 cap — +36/40/60% observed on uncorrupted rings; displayed = final). Convert when uncorrupted and:
  1. *no quality*: mana mods × 1.2, floored.
  2. *non-mana quality q%*: re-catalysting WIPES it — mods that quality was boosting revert to raw (`floor(value/(1+q))`), then mana mods × 1.2. Verified boost scope of an elemental catalyst (vs tier magnitude ranges in fetch JSON): its element's single-res line, its element's "X and Chaos Resistances" dual line, and **"+#% to all Elemental Resistances"** (all-res reverts for ALL three elements). Attribute-type quality EXISTS and boosts every attribute mod (str/dex/int/all-attr) — but user-confirmed 2026-07-09 it's safe to ignore: nobody applies it in practice (poor value), so listings virtually never carry it.
  3. *mana quality q% < 20*: `floor(value/(1+q) × 1.2)` on mana mods.
  Tip: fetch JSON carries each mod's tier roll range (`explicitMods[].mods[].magnitudes`) — displayed > tier max is how you detect quality-boosted lines empirically (beware false positives from two merged same-stat mods).
- **Mnemonic Ring base = the MOM/EB premium ring base**: implicit `8% increased maximum Mana` (7% seen at lower quality). Market 2026-07: 240+ flat mana + 15-16% total inc + ~50 attrs + 40% quality ≈ **29-30 div** — roughly 900-1000 mana_eq per ring, the single densest mana source of any slot.

## Corruption enchant on gloves, and Orb of Sacrifice upgrades (2026-12-21, 1.0)

- Gloves' Vaal-corruption enchant pool (poe2db `Gloves_<attr>`, group `Corrupted`) has **9 families, weight 1 each, ilvl 1**. The pool is the same for all six attribute pages. `+1 to Maximum Frenzy Charges` is one of them, so the odds are 1/9 given an enchant outcome.
- Vaal Orb on non-unique equipment has 4 outcomes: no change, reroll up to 3 mods, add an enchant, add a socket. The wiki says they "seem equally likely" (an estimate, not data). So one Vaal Orb ≈ 1/36 chance of the frenzy enchant. Omen of Corruption (removes "no change") is drop-disabled. The Atziri's Soul Cores do the same job, but they need a socket and cost about 0.1–0.2 div each, which roughly cancels what they save.
- **Kopec's Orb of Sacrifice** (rare armour; the Kamasa's / Yaomac's / Yugul's versions are for jewellery, weapons/quivers and jewels) replaces a corruption enchant with its `CorruptionUpgrade…` version and **removes one random explicit mod**. No failure chance is stated anywhere. Each enchant can be upgraded once. On gloves the upgrade turns +1 frenzy into **+2 frenzy**, +1 melee skills into +2, (15–25)% ES into (40–60)%, and 10–15% penetration into 25–40%. Drops from Atziri's Royal Trove. Market price ≈ 0.09 div (2026-12-21).
- Planning the removal: the chance of keeping the item = the share of mods whose loss still leaves the target met. On a 6-mod glove whose life comes from one mod and whose res comes from two mods, that is 3/6. Res redundancy (three res mods, any two ≥ target) raises it to 5/6, but those bases cost 2–75 div versus 0.1–0.5 div, which is not worth it when about 36 bases are spent per Vaal hit.
- Fill the base to 6 mods with Exalted Orbs **before** corrupting. The extra mods are the ones Kopec can remove safely: a 4-mod base keeps the target 1/4 of the time, a 6-mod base 3/6, and the 2 exalts cost about 2 ex. If the user is willing to fill, drop the 6-mod filter from the base search. Measured 2026-12-21 (life ≥120 / res ≥60): counting the exalts, the cheapest 72 bases came to 1.73 div without the filter versus 1.83 div with it. The saving is small, but the pool of bases to pick from is larger.

## Perfect Essence on a full item removes a mod of the essence's own affix type (user-taught 2026-12-25, 1.0)

- A Perfect Essence "removes a random modifier and adds a guaranteed one". When the item already has **all six explicit mods**, the removed mod is always one of the **same affix type as the essence's mod**, because that is the only way to make room for it. Example: Perfect Essence of Battle on a two-handed sword adds `+3 to Level of all Attack Skills`, which is a **suffix**, so on a full sword it replaces one of the three suffixes and never touches a prefix.
- So the cheap way to put the essence mod on a base with good prefixes: buy a base whose three prefixes are the ones you want and whose suffixes are junk, **fill every open slot with Exalted Orbs first**, then use the essence. **No Omen of Dextral / Sinistral Crystallisation is needed** — the omen only matters when the item is not full, where the removal could hit a prefix.
- What is still random: which of the three suffixes is replaced. A base with one wanted suffix (attack speed, for instance) keeps it 2 times out of 3. When ranking bases, count only the prefixes as certain.
- Prefix or suffix is readable from the fetch result: each `explicitMods[i]` entry has `mods[j].tier` such as `P2` or `S1` (the letter is the affix type), plus `domain` (`explicit`, `crafted`, `fractured`, `desecrated`). Essence mods come back with `domain: crafted` and the mod name "of the Essence". (An earlier note here said the API did not expose this; that was a misreading — the letters are inside `explicitMods`, not under `extended`.)
- An item normally holds one crafted modifier. Swords listed with two (an essence `+3 to Level of all Attack Skills` plus a crafted flat physical mod) carry the augment **Astrid's Creativity** ("Can have 1 additional Crafted Modifier") in one socket — see the socket-bound note in [api-quirks.md](api-quirks.md).

