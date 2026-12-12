"""Generate headless_boot.lua from PoB's official HeadlessWrapper.lua.

The sources are fetched from GitHub at the tag matching the *installed* PoB
version (read from its manifest.xml), so the boot file always lines up with the
copy it will actually drive. Downloads are cached under cache/.

  HeadlessWrapper.lua       the official headless entry point
  _SimpleGraphic.def.lua    the stubs for everything the C++ host provides.
                            Since PoB 2.68/2.69 the wrapper dofile()s this file
                            instead of defining the stubs itself; it only exists
                            in the repository, not in an installation, so it is
                            inlined here. Older wrappers (stubs inline) need no
                            second file.

The result is one self-contained file. Three host functions that the stubs
leave empty get real bodies, defined after the stubs and before
dofile("Launch.lua") -- so they are in place when PoB loads timeless jewel data
during OnInit. Patching them from the host afterwards is too late.

  NewFileSearch()  stub returns nil, so DataJewelFileLoader can never see the
                   .bin cache and always falls through to the compressed path.
  Inflate()        stub returns "", which the loader then writes over the .bin
                   cache -- silently destroying it. We refuse instead of
                   corrupting; pob.py pre-builds every cache with zlib.
  Deflate()        same reasoning.

Usage:
    python make_boot.py                 # fetch for the installed version
    python make_boot.py path/to/HeadlessWrapper.lua [path/to/_SimpleGraphic.def.lua]
"""
import io
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DST = os.path.join(HERE, "headless_boot.lua")
CACHE = os.path.join(HERE, "cache")
RAW = ("https://raw.githubusercontent.com/PathOfBuildingCommunity/"
       "PathOfBuilding/v{version}/src/{name}")
WRAPPER = "HeadlessWrapper.lua"
STUBS = "_SimpleGraphic.def.lua"

LOAD_STUBS = 'dofile("%s")' % STUBS
LAUNCH = 'dofile("Launch.lua")'

NEW_FILE_SEARCH = '''function NewFileSearch(spec, findDirectories)
	-- [headless] The stub returned nil, which makes DataJewelFileLoader treat
	-- every .bin cache as missing. Report real files instead.
	if type(spec) ~= "string" or spec:find("%*") then
		return nil
	end
	local f = io.open(spec, "rb")
	if not f then
		return nil
	end
	f:close()
	local name = spec:match("([^/\\\\]+)$")
	-- The loader keeps a cache only while the .bin is NEWER than the archive
	-- it came from, and it asks about both through this same function. Lua 5.1
	-- cannot stat, so report the answer that is true by construction: our .bin
	-- caches are always rebuilt from the current archives before boot.
	local mtime = spec:sub(-4) == ".bin" and 2 ^ 40 or 0
	local handle = { }
	function handle:GetFileName() return name end
	function handle:GetFileSize() return 0 end
	function handle:GetFileModifiedTime() return mtime end
	function handle:NextFile() return false end
	return handle
end'''

INFLATE = '''function Inflate(data)
	-- [headless] The stub returned "", and DataJewelFileLoader writes that
	-- straight over the .bin cache -- a silent zero-byte corruption of the
	-- PoB installation. Fail loudly instead.
	--
	-- This cannot be delegated to the Python host: LuaJIT faults when a ctypes
	-- callback returns a value to it. The host works around it instead --
	-- pob.py pre-builds the jewel caches with zlib, and decodes/encodes build
	-- share codes itself (load_build_code / export_code), so PoB never has to.
	error("Inflate() is unavailable headless. Use pob.load_build_code() for "
	      .. "import codes; jewel caches are pre-built by pob.py.", 2)
end'''

DEFLATE = '''function Deflate(data)
	-- [headless] See Inflate above. Build share codes are produced by
	-- pob.export_code(), which compresses build:SaveDB("code") in Python.
	error("Deflate() is unavailable headless. Use pob.export_code().", 2)
end'''

OVERRIDES = ("-- [headless] real bodies for three host functions; these replace the stubs above\n"
             + NEW_FILE_SEARCH + "\n\n" + INFLATE + "\n\n" + DEFLATE + "\n\n")


def fetch(version, name):
    """Return the named source file for `version`, downloading it once."""
    if not os.path.isdir(CACHE):
        os.makedirs(CACHE)
    stem, ext = os.path.splitext(name)
    cached = os.path.join(CACHE, "%s.v%s%s" % (stem, version, ext))
    if os.path.exists(cached):
        print("using cached %s" % os.path.basename(cached))
        return io.open(cached, encoding="utf-8").read()

    url = RAW.format(version=version, name=name)
    print("fetching %s" % url)
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            text = r.read().decode("utf-8")
    except Exception as exc:
        raise SystemExit(
            "could not fetch %s for PoB v%s (%s).\n"
            "Pass local copies instead: make_boot.py %s %s" % (name, version, exc, WRAPPER, STUBS))
    io.open(cached, "w", encoding="utf-8", newline="\n").write(text)
    return text


def main():
    args = sys.argv[1:]
    stubs = None
    if 1 <= len(args) <= 2:
        src = io.open(args[0], encoding="utf-8").read()
        print("using local %s" % args[0])
        if len(args) == 2:
            stubs = io.open(args[1], encoding="utf-8").read()
            print("using local %s" % args[1])
    elif not args:
        # imported here so a local-file run needs no PoB installation
        from pob import install_version
        version = install_version()
        if not version:
            raise SystemExit("could not read the installed PoB version")
        print("installed PoB version: %s" % version)
        src = fetch(version, WRAPPER)
        if LOAD_STUBS in src:
            stubs = fetch(version, STUBS)
    else:
        raise SystemExit("usage: make_boot.py [%s [%s]]" % (WRAPPER, STUBS))

    if LAUNCH not in src:
        raise SystemExit("expected %s in the wrapper -- its layout changed, read it and adapt" % LAUNCH)
    if LOAD_STUBS in src:
        if not stubs:
            raise SystemExit("this wrapper loads %s; pass that file as the second argument" % STUBS)
        # its own block, so the file's locals do not leak into the wrapper
        src = src.replace(LOAD_STUBS, "-- [headless] %s, inlined\ndo\n%s\nend\n" % (STUBS, stubs), 1)
    elif "function Inflate" not in src:
        raise SystemExit("the wrapper neither loads %s nor defines the host stubs itself -- "
                         "its layout changed, read it and adapt" % STUBS)
    # after the stubs, before PoB starts: later definitions replace the stubs
    src = src.replace(LAUNCH, OVERRIDES + LAUNCH, 1)

    header = ("-- GENERATED by make_boot.py from PoB's HeadlessWrapper.lua.\n"
              "-- Do not edit by hand; re-run make_boot.py after a PoB update.\n")
    # HeadlessWrapper opens with a `#@` marker line, and Lua only skips a
    # leading `#` on line 1 -- so the header has to go after it.
    first, sep, rest = src.partition("\n")
    out = (first + sep + header + rest) if first.startswith("#") else (header + src)

    io.open(DST, "w", encoding="utf-8", newline="\n").write(out)
    print("wrote %s (%d lines)" % (DST, out.count("\n") + 1))


if __name__ == "__main__":
    main()
