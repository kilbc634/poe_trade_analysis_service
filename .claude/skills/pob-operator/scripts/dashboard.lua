-- Text dashboards for a headless PoB: what a player sees on the Calcs and Configuration
-- tabs, produced by PoB's own section list, cell formatter, breakdown-popup builder and
-- per-option "shown" functions -- nothing here re-implements a calculation.
--
-- Load once per engine, then call:
--   python slot.py -s NAME eval --file <skill>/scripts/dashboard.lua
--   python slot.py -s NAME eval "return Dash.calcs()"
--   python slot.py -s NAME eval "return Dash.calcs{breakdown={'Resists','Attributes'}}"
--   python slot.py -s NAME eval "return Dash.config()"
--   python slot.py -s NAME eval "return Dash.all()" --out .pob-operator/dash/NAME-before.txt
-- Compare two saved dashboards with:  git diff --no-index A.txt B.txt
-- "attempt to index global 'Dash' (a nil value)" = the slot was restarted; load the file again.
--
-- One row / one option per line, in PoB's own order, so a line diff of two outputs is a
-- faithful list of what moved on the panels. This file deliberately does not classify or
-- judge the differences.

local Dash = {}

local function clean(s)
	return (tostring(s == nil and "" or s):gsub("%^x%x%x%x%x%x%x", ""):gsub("%^%d", ""))
end
local function oneLine(s) return (clean(s):gsub("%s*\n%s*", " ")) end

local function refresh()
	-- same call the Calcs tab makes each frame; makes mainEnv/calcsEnv match the build as it stands
	build.calcsTab:BuildOutput()
end

local function matches(label, wanted)
	if wanted == true then return true end
	if type(wanted) ~= "table" then return false end
	local low = label:lower()
	for _, w in ipairs(wanted) do
		if low:find(tostring(w):lower(), 1, true) then return true end
	end
	return false
end

local function header(out)
	local env = build.calcsTab.mainEnv
	local skill = env and env.player and env.player.mainSkill
	local ge = skill and skill.activeEffect and skill.activeEffect.grantedEffect
	local group = build.skillsTab.socketGroupList[build.mainSocketGroup]
	out[#out + 1] = ("Build: %s | level %s | main skill: %s (socket group %s%s)"):format(
		clean(build.buildName), tostring(build.characterLevel), tostring(ge and ge.name),
		tostring(build.mainSocketGroup), group and group.slot and (", in " .. group.slot) or "")
	local w = build.controls.warnings
	local lines = (w and w.lines) or {}
	out[#out + 1] = "Sidebar warnings: " .. (#lines == 0 and "none" or "")
	for _, l in ipairs(lines) do out[#out + 1] = "  ! " .. oneLine(l) end
end

------------------------------------------------------------------------ Calcs tab

local function breakdownLines(colData, indent)
	local bd = build.calcsTab.controls.breakdown
	local out = {}
	bd:SetBreakdownData()
	bd:SetBreakdownData(colData, false)
	for _, sec in ipairs(bd.sectionList or {}) do
		if sec.type == "TEXT" then
			for _, line in ipairs(sec.lines) do out[#out + 1] = indent .. oneLine(line) end
		elseif sec.type == "TABLE" then
			local cols = {}
			for _, col in ipairs(sec.colList) do
				for _, row in ipairs(sec.rowList) do
					if row[col.key] ~= nil and tostring(row[col.key]) ~= "" then cols[#cols + 1] = col; break end
				end
			end
			if sec.label then out[#out + 1] = indent .. "[" .. oneLine(sec.label) .. "]" end
			local hdr = {}
			for _, col in ipairs(cols) do hdr[#hdr + 1] = oneLine(col.label) end
			out[#out + 1] = indent .. table.concat(hdr, " | ")
			for _, row in ipairs(sec.rowList) do
				local cells = {}
				for _, col in ipairs(cols) do cells[#cells + 1] = oneLine(row[col.key]) end
				out[#out + 1] = indent .. table.concat(cells, " | ")
			end
			if sec.footer then out[#out + 1] = indent .. oneLine(sec.footer) end
		end
	end
	bd:SetBreakdownData()
	return out
end

local function calcsBody(opts, out)
	local ct = build.calcsTab
	local actor = ct.calcsEnv.player
	for _, section in ipairs(ct.sectionList) do
		if ct:CheckFlag(section, actor) then
			for _, subSec in ipairs(section.subSection) do
				local label = oneLine(subSec.label)
				if not opts.sections or matches(label, opts.sections) then
					local extra = subSec.data.extra and oneLine(formatCalcStr(subSec.data.extra, actor)) or ""
					out[#out + 1] = ("== %s%s"):format(label, extra ~= "" and ("  " .. extra) or "")
					for _, rowData in ipairs(subSec.data) do
						if ct:CheckFlag(rowData, actor) then
							local vals, cells = {}, {}
							for _, colData in ipairs(rowData) do
								if colData.format and ct:CheckFlag(colData, actor) then
									local ok, txt = pcall(formatCalcStr, colData.format, actor, colData)
									vals[#vals + 1] = ok and oneLine(txt) or "<error>"
									cells[#cells + 1] = colData
								end
							end
							-- rows that are UI controls rather than values (the skill pickers) draw no text
							if table.concat(vals) ~= "" then
								local rowLabel = oneLine(rowData.label or "")
								out[#out + 1] = ("%s: %s"):format(rowLabel, table.concat(vals, " | "))
								if opts.breakdown and matches(label, opts.breakdown) then
									for i, colData in ipairs(cells) do
										if #colData > 0 then
											local ok, lines = pcall(breakdownLines, colData, "      ")
											if ok and #lines > 0 then
												out[#out + 1] = ("    > sources of %s%s"):format(rowLabel,
													#cells > 1 and (" [column " .. i .. "]") or "")
												for _, l in ipairs(lines) do out[#out + 1] = l end
											end
										end
									end
								end
							end
						end
					end
				end
			end
		end
	end
end

-------------------------------------------------------------------- Configuration tab

local USED = {
	ifCond = "conditionsUsed", ifMinionCond = "minionConditionsUsed", ifEnemyCond = "enemyConditionsUsed",
	ifMult = "multipliersUsed", ifEnemyMult = "enemyMultipliersUsed", ifStat = "perStatsUsed",
	ifEnemyStat = "enemyPerStatsUsed", ifMod = "modsUsed",
}
local USED_ORDER = { "ifCond", "ifMinionCond", "ifEnemyCond", "ifMult", "ifEnemyMult", "ifStat", "ifEnemyStat", "ifMod" }
local OTHER_IF = { "ifSkill", "ifNode", "ifFlag", "ifSkillFlag", "ifSkillData", "ifTagType", "ifOption", "ifCondTrue" }

local function sourceName(src)
	src = clean(src)
	local kind, _, rest = src:match("^(%a+):(%d+):(.+)$")
	if kind then return kind .. ": " .. rest end
	local nodeId = src:match("^Tree:(%d+)$")
	if nodeId then
		local node = build.spec.nodes[tonumber(nodeId)]
		return "Tree: " .. (node and node.dn or nodeId)
	end
	return src
end

local function reasons(varData, env)
	local seen, out = {}, {}
	for _, key in ipairs(USED_ORDER) do
		local v = varData[key]
		if v then
			for _, name in ipairs(type(v) == "table" and v or { v }) do
				for _, mod in ipairs((env[USED[key]] and env[USED[key]][name]) or {}) do
					local src = sourceName(mod.source)
					if not seen[src] then seen[src] = true; out[#out + 1] = src end
				end
			end
		end
	end
	table.sort(out)   -- stable across runs, so two outputs diff cleanly
	for _, key in ipairs(OTHER_IF) do
		local v = varData[key]
		if v then out[#out + 1] = key .. "=" .. (type(v) == "table" and table.concat(v, "/") or tostring(v)) end
	end
	return out
end

local function showValue(v)
	if type(v) == "boolean" then return v and "ON" or "off" end
	if v == nil then return "-" end
	return oneLine(v)
end

local function configBody(opts, out)
	local cfg = build.configTab
	local env = build.calcsTab.mainEnv
	local input = cfg.configSets[cfg.activeConfigSetId].input
	Dash._varList = Dash._varList or LoadModule("Modules/ConfigOptions")
	local summaryAt = #out + 1
	local hidden = {}
	local total, shown, changed = 0, 0, 0
	local section, printedSection
	for _, varData in ipairs(Dash._varList) do
		if varData.section then
			section = varData.section
		elseif varData.var then
			total = total + 1
			local control = cfg.varControls[varData.var]
			local value, default = input[varData.var], cfg.defaultState[varData.var]
			local isSet = value ~= nil and value ~= default and not (value == false and default == nil)
			local ok, isShown = pcall(function() return control and control.shown() end)
			local label = oneLine(varData.label or varData.var)
			if ok and isShown then
				shown = shown + 1
				if isSet then changed = changed + 1 end
				if section ~= printedSection then out[#out + 1] = "== " .. tostring(section); printedSection = section end
				local tail = ""
				if opts.why ~= false then
					local why = reasons(varData, env)
					if #why > 0 then
						local first = {}
						for i = 1, math.min(3, #why) do first[i] = why[i] end
						tail = "   <- " .. table.concat(first, "; ") .. (#why > 3 and (" (+" .. (#why - 3) .. " more)") or "")
					end
				end
				out[#out + 1] = ("%s %s = %s%s%s"):format(isSet and "*" or " ", label, showValue(value),
					isSet and ("  (default " .. showValue(default) .. ")") or "", tail)
			elseif isSet then
				hidden[#hidden + 1] = ("* %s / %s = %s"):format(tostring(section), label, showValue(value))
			end
		end
	end
	if #hidden > 0 then
		out[#out + 1] = "== SET BUT NOT SHOWN (changed from default, yet nothing in the build uses it any more)"
		for _, h in ipairs(hidden) do out[#out + 1] = h end
	end
	table.insert(out, summaryAt, ("Configuration: %d of %d options shown, %d changed from default (* = changed, <- = what makes it relevant)")
		:format(shown, total, changed))
end

---------------------------------------------------------------------------- public

local function build_text(parts, opts)
	opts = type(opts) == "table" and opts or {}
	refresh()
	local out = {}
	header(out)
	for _, part in ipairs(parts) do part(opts, out) end
	return table.concat(out, "\n")
end

-- opts.breakdown: true = every cell's popup; {"Resists", ...} = only subsections whose title
--                 contains one of these texts (case-insensitive).
-- opts.sections:  {"Resists", ...} = print only those subsections.
function Dash.calcs(opts) return build_text({ calcsBody }, opts) end

-- opts.why = false to drop the "<- which mods make this option relevant" tail.
function Dash.config(opts) return build_text({ configBody }, opts) end

-- Configuration followed by Calcs, for saving to a file and diffing later. Takes the same opts.
function Dash.all(opts) return build_text({ configBody, calcsBody }, opts) end

rawset(_G, "Dash", Dash)
return "Dash loaded: Dash.calcs(opts) Dash.config(opts) Dash.all(opts)"
