"""Render an editable network diagram or check a collection. Python 3.9+ and a local Chrome-family browser."""

import argparse
import base64
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def browser():
    names = ["google-chrome", "chromium", "chromium-browser", "chrome", "msedge",
             "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
             "/Applications/Chromium.app/Contents/MacOS/Chromium"]
    for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        if var in os.environ:
            names.extend(str(Path(os.environ[var]) / app) for app in
                         ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"))
    for name in ([os.environ["CHROME"]] if os.environ.get("CHROME") else names):
        if found := shutil.which(name):
            return found
    raise ValueError("Set CHROME to a local Chrome, Chromium or Edge executable")


# Keep all input inert, including strings containing HTML or script delimiters.
PAGE = """<!doctype html><meta charset="utf-8">
<script type="application/json" id="input">INPUT_JSON</script>
<body style="margin:0"><script>
RENDERER
const {records, widths, check, scale} = JSON.parse(document.getElementById('input').textContent);
function finish(result) {
  const out = document.createElement('pre');
  out.textContent = JSON.stringify(result);
  document.body.replaceChildren(out);
}
async function render() {
  for (const [i, net] of records.entries()) {
    try {
      validateNetwork(net);
      for (const width of widths) {
        const svg = drawNetwork(net.name, net, width);
        document.body.replaceChildren(svg);
        checkLayout(svg);
        if (check) continue;
        const xml = new XMLSerializer().serializeToString(svg);
        const img = new Image();
        img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(xml);
        await img.decode();
        const canvas = document.createElement('canvas');
        canvas.width = img.width * scale;
        canvas.height = img.height * scale;
        canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
        const png = canvas.toDataURL('image/png').split(',')[1];
        if (!png) throw new Error('PNG is too large. Reduce --scale or split the view.');
        return finish({xml, png});
      }
    } catch (e) {
      return finish({error: 'Record ' + (i + 1) + ' (' + net?.name + '): ' + e.message});
    }
  }
  finish({checked: records.length * widths.length});
}
render();
</script>"""


def run(records, widths, check, scale):
    renderer = Path(__file__).with_name("network.js").read_text(encoding="utf-8")
    payload = json.dumps(dict(records=records, widths=widths, check=check, scale=scale), allow_nan=False)
    page = PAGE.replace("RENDERER", renderer).replace("INPUT_JSON", payload.replace("<", r"\u003c"))
    with tempfile.TemporaryDirectory(prefix="network-") as tmp:
        src = Path(tmp) / "render.html"
        src.write_text(page, encoding="utf-8")
        proc = subprocess.run([browser(), "--headless", "--disable-background-networking", "--disable-extensions",
                               "--no-first-run", "--user-data-dir=" + str(Path(tmp) / "profile"),
                               "--virtual-time-budget=10000", "--dump-dom", src.as_uri()],
                              capture_output=True, timeout=90)
        result = re.search(r"<pre>(.*?)</pre>", proc.stdout.decode("utf-8"), re.S)
        if proc.returncode or not result:
            raise ValueError(f"Browser failed to render (exit {proc.returncode}). Check CHROME and local headless support.")
        data = json.loads(html.unescape(result[1]))
        if "error" in data:
            raise ValueError(data["error"])
        return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="one JSON record, or an array with --check")
    parser.add_argument("output", type=Path, nargs="?", help="base path for .svg and .png")
    parser.add_argument("--width", type=int, choices=(360, 680, 1020), help="layout width, default 1020 or all for --check")
    parser.add_argument("--scale", type=int, choices=(1, 2, 3), default=1, help="PNG pixel density")
    parser.add_argument("--check", action="store_true", help="validate records and measure layouts without saving files")
    args = parser.parse_args()
    if args.check and args.output:
        parser.error("--check does not write output files")
    if not args.check and not args.output:
        parser.error("Supply an output base path or --check")
    try:
        obj = json.loads(args.input.read_text(encoding="utf-8"))
        records = obj if isinstance(obj, list) else [obj]
        if not records or (not args.check and len(records) != 1):
            parser.error("Supply one record to render, or one or more to check")
        widths = [args.width] if args.width else ([360, 680, 1020] if args.check else [1020])
        data = run(records, widths, args.check, args.scale)
        if args.check:
            print(f"Checked {len(records)} records and {data['checked']} layouts")
        else:
            png = base64.b64decode(data["png"], validate=True)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            svg_path = Path(str(args.output) + ".svg")
            png_path = Path(str(args.output) + ".png")
            svg_path.write_text(data["xml"], encoding="utf-8")
            png_path.write_bytes(png)
            print(svg_path, png_path, sep="\n")
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
