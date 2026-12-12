"""Generate headless_boot.lua from PoB-PoE2's official HeadlessWrapper.lua.

Two files are fetched from GitHub at the tag matching the *installed* PoB
version (read from its manifest.xml), so the boot file always lines up with the
copy it will actually drive. Downloads are cached under cache/.

  HeadlessWrapper.lua       the official headless entry point
  _SimpleGraphic.def.lua    the stubs for everything the C++ host provides; the
                            wrapper dofile()s it, but it only exists in the
                            repository, not in an installation

The result is one self-contained file: the stub file is inlined where the
wrapper would have loaded it, and Inflate() / Deflate() get real bodies.

  Inflate() / Deflate()   the stubs return "", and PoB writes that straight to
                          disk in places (timeless jewel caches). They are bound
                          to the installation's own zlib1.dll through LuaJIT's
                          FFI instead -- the same library the GUI host uses.

Usage:
    python make_boot.py                                   # fetch for the installed version
    python make_boot.py HeadlessWrapper.lua _SimpleGraphic.def.lua    # use local copies
"""
import io
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DST = os.path.join(HERE, "headless_boot.lua")
CACHE = os.path.join(HERE, "cache")
RAW = ("https://raw.githubusercontent.com/PathOfBuildingCommunity/"
       "PathOfBuilding-PoE2/v{version}/src/{name}")
WRAPPER = "HeadlessWrapper.lua"
STUBS = "_SimpleGraphic.def.lua"

LOAD_STUBS = 'dofile("%s")' % STUBS
LAUNCH = 'dofile("Launch.lua")'

ZLIB = r'''-- [headless] Inflate() / Deflate(): the stubs return "". Bind the installation's
-- own zlib1.dll instead (the process runs with the installation as its working
-- directory, so the plain name resolves to PoB's copy).
do
	local ffi = require("ffi")
	ffi.cdef[[
		typedef struct {
			const uint8_t *next_in;  unsigned int avail_in;  unsigned long total_in;
			uint8_t       *next_out; unsigned int avail_out; unsigned long total_out;
			const char *msg; void *state;
			void *zalloc; void *zfree; void *opaque;
			int data_type; unsigned long adler; unsigned long reserved;
		} pob_headless_z_stream;
		const char *zlibVersion(void);
		int inflateInit2_(pob_headless_z_stream *strm, int windowBits, const char *version, int stream_size);
		int inflate(pob_headless_z_stream *strm, int flush);
		int inflateEnd(pob_headless_z_stream *strm);
		int deflateInit2_(pob_headless_z_stream *strm, int level, int method, int windowBits, int memLevel, int strategy, const char *version, int stream_size);
		int deflate(pob_headless_z_stream *strm, int flush);
		int deflateEnd(pob_headless_z_stream *strm);
	]]
	local z = ffi.load("zlib1")
	local CHUNK = 65536
	local Z_FINISH, Z_STREAM_END, Z_BUF_ERROR = 4, 1, -5
	local size = ffi.sizeof("pob_headless_z_stream")

	local function run(strm, step, finish, data)
		local buf = ffi.new("uint8_t[?]", CHUNK)
		local out = { }
		strm.next_in = data
		strm.avail_in = #data
		local rc
		repeat
			strm.next_out = buf
			strm.avail_out = CHUNK
			rc = step(strm, Z_FINISH)
			local got = CHUNK - strm.avail_out
			if got > 0 then
				out[#out + 1] = ffi.string(buf, got)
			end
			-- 0 / Z_BUF_ERROR with output produced = "give me more room"; with none = truncated input
		until (rc ~= 0 and rc ~= Z_BUF_ERROR) or got == 0
		finish(strm)
		if rc ~= Z_STREAM_END then
			return nil, "zlib error " .. tostring(rc)
		end
		return table.concat(out)
	end

	function Inflate(data)
		if type(data) ~= "string" then
			return nil, "Inflate: expected a string"
		end
		local strm = ffi.new("pob_headless_z_stream")
		-- 15 + 32: zlib or gzip header, detected automatically (as the GUI host does)
		local rc = z.inflateInit2_(strm, 47, z.zlibVersion(), size)
		if rc ~= 0 then
			return nil, "zlib inflateInit failed: " .. tostring(rc)
		end
		return run(strm, z.inflate, z.inflateEnd, data)
	end

	function Deflate(data, isGzip)
		if type(data) ~= "string" then
			return nil, "Deflate: expected a string"
		end
		local strm = ffi.new("pob_headless_z_stream")
		-- level 9, Z_DEFLATED, 15 (+16 for a gzip header), memLevel 8, default strategy
		local rc = z.deflateInit2_(strm, 9, 8, isGzip and 31 or 15, 8, 0, z.zlibVersion(), size)
		if rc ~= 0 then
			return nil, "zlib deflateInit failed: " .. tostring(rc)
		end
		return run(strm, z.deflate, z.deflateEnd, data)
	end
end

'''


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
            "could not fetch %s for PoB-PoE2 v%s (%s).\n"
            "Pass local copies instead: make_boot.py %s %s" % (name, version, exc, WRAPPER, STUBS))
    io.open(cached, "w", encoding="utf-8", newline="\n").write(text)
    return text


def main():
    args = sys.argv[1:]
    if len(args) == 2:
        src = io.open(args[0], encoding="utf-8").read()
        stubs = io.open(args[1], encoding="utf-8").read()
        print("using local %s and %s" % (args[0], args[1]))
    elif not args:
        # imported here so a local-file run needs no PoB installation
        from pob import install_version
        version = install_version()
        if not version:
            raise SystemExit("could not read the installed PoB version")
        print("installed PoB (PoE2) version: %s" % version)
        src = fetch(version, WRAPPER)
        stubs = fetch(version, STUBS) if LOAD_STUBS in src else None
    else:
        raise SystemExit("usage: make_boot.py [%s %s]" % (WRAPPER, STUBS))

    if LAUNCH not in src:
        raise SystemExit("expected %s in the wrapper -- its layout changed, read it and adapt" % LAUNCH)
    if LOAD_STUBS in src:
        if not stubs:
            raise SystemExit("the wrapper loads %s but no copy of it was given" % STUBS)
        # its own block, so the file's locals do not leak into the wrapper
        src = src.replace(LOAD_STUBS, "-- [headless] %s, inlined\ndo\n%s\nend\n" % (STUBS, stubs), 1)
    elif "function Inflate" not in src:
        raise SystemExit("the wrapper neither loads %s nor defines the host stubs itself -- "
                         "its layout changed, read it and adapt" % STUBS)
    # after the stubs, before PoB starts: the definitions here replace the stubs'
    src = src.replace(LAUNCH, ZLIB + LAUNCH, 1)

    header = ("-- GENERATED by make_boot.py from PoB-PoE2's HeadlessWrapper.lua.\n"
              "-- Do not edit by hand; re-run make_boot.py after a PoB update.\n")
    # HeadlessWrapper opens with a `#@` marker line, and Lua only skips a
    # leading `#` on line 1 -- so the header has to go after it.
    first, sep, rest = src.partition("\n")
    out = (first + sep + header + rest) if first.startswith("#") else (header + src)

    io.open(DST, "w", encoding="utf-8", newline="\n").write(out)
    print("wrote %s (%d lines)" % (DST, out.count("\n") + 1))


if __name__ == "__main__":
    main()
