"""Controller: recover a file from an agent's output record when its file-writing tool refused to write it.

Use only when an agent reports that it could not write a file and put the full text in its final message
instead, after a marker line of its own.

    python extract_doc.py "<lab>\\_control\\run\\<name>\\stream.jsonl" "<marker line>" "<absolute path to write>"

Writes the text that follows the last occurrence of the marker, exactly as the agent wrote it.
"""
import io, json, os, sys


def main():
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    path, marker, out = sys.argv[1], sys.argv[2], sys.argv[3]
    best = [None]

    def walk(o):
        if isinstance(o, str):
            if marker in o and (best[0] is None or len(o) >= len(best[0])):
                best[0] = o
        elif isinstance(o, dict):
            for v in o.values(): walk(v)
        elif isinstance(o, list):
            for v in o: walk(v)

    for line in io.open(path, encoding="utf-8", errors="replace"):
        line = line.strip()
        if line:
            try: walk(json.loads(line))
            except ValueError: pass
    if not best[0]:
        sys.exit("marker %r not found in %s" % (marker, path))
    body = best[0][best[0].rindex(marker):]
    body = body[body.index("\n"):].lstrip("\n") if "\n" in body else ""
    os.makedirs(os.path.dirname(out), exist_ok=True)
    io.open(out, "w", encoding="utf-8", newline="\n").write(body.rstrip() + "\n")
    print("wrote %s (%d characters)" % (out, len(body)))


if __name__ == "__main__":
    main()
