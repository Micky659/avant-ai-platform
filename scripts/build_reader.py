"""Put the reader page together: one HTML file that works offline, with its fingerprint in web/reader/README.md.

    python scripts/build_reader.py            build
    python scripts/build_reader.py --check    fail if the built page is not up to date (used by the tests)

No packager is needed. The modules are wrapped in functions in the order they need each other.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from avant import __version__  # noqa: E402
from avant.check.split import RULES  # noqa: E402

READER, STATIC = ROOT / "web" / "reader", ROOT / "web" / "static"
PAGE, README = READER / "avant-reader.html", READER / "README.md"
MODULES = [("seal", READER / "src/seal.js"), ("limits", READER / "src/limits.js"), ("split", READER / "src/split.js"),
           ("report", READER / "src/report.js"), ("record", READER / "src/record.js"), ("tie", STATIC / "js/tie.js"),
           ("ui", READER / "src/ui.js")]
FONTS = [("Atkinson Next", "atkinson-next.woff2", "200 800"), ("STIX Two", "stix-two.woff2", "400 700")]


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def script() -> str:
    out = ['"use strict";']
    for name, path in MODULES:
        src = text(path)
        src = re.sub(r'^import \{([^}]*)\} from "\./(\w+)\.js";$', r"const {\1} = m_\2;", src, flags=re.M)
        names = re.findall(r"^export (?:const|function\*?|class) (\w+)", src, flags=re.M)
        src = re.sub(r"^export ", "", src, flags=re.M)
        if re.search(r"^(import|export) ", src, flags=re.M) or "</script" in src:
            raise SystemExit(f"{path.name}: this kind of import, export or text cannot be packed.")
        out.append(f"const m_{name} = (() => {{\n{src.strip()}\nreturn {{ {', '.join(names)} }};\n}})();")
    return "\n".join(out)


def style() -> str:
    faces = "\n".join(f'@font-face {{ font-family: "{family}"; font-weight: {weight}; src: url("data:font/woff2;base64,'
                      f'{b64((STATIC / "fonts" / file).read_bytes())}") format("woff2"); }}' for family, file, weight in FONTS)
    base = re.sub(r"@font-face \{.*?\}\n", "", text(STATIC / "css/base.css"), flags=re.S)
    return f"{faces}\n{base}\n{text(READER / 'src/reader.css')}"


def build() -> str:
    code, logo = script(), text(STATIC / "img/logo.svg").strip()
    digest = b64(hashlib.sha256(code.encode()).digest())
    fill = {"SCRIPT_HASH": f"sha256-{digest}", "ICON": b64(logo.encode()), "STYLE": style(), "LOGO": logo.replace("<svg ", '<svg aria-hidden="true" ', 1),
            "VERSION": __version__, "RULES": json.dumps(RULES, ensure_ascii=False).replace("<", "\\u003c"),
            "SAMPLE": b64((READER / "src/sample.zip").read_bytes()), "SCRIPT": code}
    return re.sub(r"\{\{(\w+)\}\}", lambda m: fill[m[1]], text(READER / "src/page.html"))


def readme(page: str) -> str:
    return f"""# Avant reader page

One HTML file for the person who receives a report. It checks that the file is the sealed version, draws random sentences,
shows each one beside its passage and says what the result proves. It works offline and contacts nothing.

1. Download [avant-reader.html](avant-reader.html) from here, not from the author of the report.
2. Compare its fingerprint with this one (SHA-256, version {__version__}):

   ```
   {hashlib.sha256(page.encode()).hexdigest()}
   ```

   Windows: `certutil -hashfile avant-reader.html SHA256`. Mac: `shasum -a 256 avant-reader.html`. Linux: `sha256sum avant-reader.html`.
3. Open it in a browser and drop in the ZIP you received, or the report and `claim-record.json`.

A clean draw shows that the sources probably back these sentences. It does not show that the sources are right or that the
recommendation is wise. The rule for the next step is a floor: a long report in which one sentence in ten is unbacked still
passes in 48 of 100 cases.

The page is put together from [`src/`](src) by `python scripts/build_reader.py`. The same steps give the same file, so you can
compare the fingerprint yourself. The hashing, the draw and the sentence splitting are tested against the Python code in
`tests/test_reader_parity.py`.
"""


def main() -> None:
    page = build()
    made = {PAGE: page, README: readme(page)}
    if "--check" in sys.argv:
        old = [p.name for p, t in made.items() if not p.is_file() or p.read_bytes().replace(b"\r\n", b"\n") != t.encode()]
        if old:
            raise SystemExit(f"Out of date: {', '.join(old)}. Run python scripts/build_reader.py.")
        print("The reader page is up to date.")
        return
    for path, content in made.items():
        path.write_bytes(content.encode())
    print(f"{PAGE.relative_to(ROOT)}: {len(page.encode()):,} bytes, SHA-256 {hashlib.sha256(page.encode()).hexdigest()}")


if __name__ == "__main__":
    main()
