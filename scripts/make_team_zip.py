"""Build the teammate zip.

Run from the project folder:   python scripts\\make_team_zip.py [--list]

Only files matched by INCLUDE are put in the zip (allow-list). Every file git
tracks must be either included or named in KNOWN_EXCLUDED, so a new source file
can never be dropped silently. A final audit scans the zip for private names
and paths and fails the build if it finds any.
"""

import fnmatch
import json
import re
import subprocess
import sys
import zipfile
from datetime import date
from pathlib import Path

TOOL = "Engineering_Knowledge_Extractor"
LAUNCHER_SRC = "scripts/run_engineering_knowledge_extractor.bat"
LAUNCHER_IN_ZIP = "Start Engineering Knowledge Extractor.bat"

SHIPPED_PACK = "polymer-sliding-bearings"

ROOT = Path(__file__).resolve().parent.parent

INCLUDE = [
    "src/**/*.py",
    "gui/api.py",
    "gui/app.js",
    "gui/index.html",
    "gui/style.css",
    "schemas/*.py",
    "schemas/*.json",
    "prompts/*.md",
    "packs/active_pack.json",
    f"packs/{SHIPPED_PACK}/pack.json",
    "run_gui.py",
    "requirements.txt",
    "requirements-gui.txt",
    ".env.example",
]

KNOWN_EXCLUDED = [
    ".github/*", "site/*", "tests/*", "papers/*", "knowledge_base/*", "docs/*",
    "packs/pfas-corrosion/*", "packs/seat-recliner/*", "packs/seat-recliner-bearing/*", "CHANGELOG_v3.md", "README.md", "gui/README.md",
    "gui/gui_settings.json", "main.py", "synthesize.py", "Setup.bat",
    "Start GUI.bat", ".gitignore", "scripts/make_team_zip.py", LAUNCHER_SRC,
]

DENY = [
    r"Saint-?Gobain", r"Willich", r"N7215177", r"hsdgermany", r"nikd09",
    r"\bNik\b", r"Claude", r"Anthropic", r"ChatGPT", r"Copilot", r"Andr[eé]\b",
    r"[A-Za-z]:\\Users\\", r"/home/", r"Co-Authored", r"AI-generated",
    r"PRO100E", r"OILES", r"Drymet", r"GGB", r"EU OEM", r"euro-cent", r"seat.?recliner",
]
# Functional prompt text, not a comment: reviewed and accepted.
AUDIT_ACCEPTED = {"prompts/Prompt_4_RAG_Optimization.md": [r"Copilot"]}


def collect():
    files = {}
    for pattern in INCLUDE:
        for p in ROOT.glob(pattern):
            if not p.is_file():
                continue
            rel = p.relative_to(ROOT).as_posix()
            if "__pycache__" in rel.split("/") or rel.endswith(".pyc"):
                continue
            files[rel] = p
    return files


def check_nothing_unclassified(included):
    try:
        tracked = subprocess.run(
            ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.splitlines()
    except Exception:
        print("note: git not available, skipped the unclassified-file check")
        return
    tracked = [t.strip('"') for t in tracked]
    unknown = [
        t for t in tracked
        if t not in included and not any(fnmatch.fnmatch(t, pat) for pat in KNOWN_EXCLUDED)
    ]
    if unknown:
        sys.exit(
            "ERROR: tracked files are neither included nor in KNOWN_EXCLUDED:\n  "
            + "\n  ".join(unknown)
            + "\nAdd each one to INCLUDE or KNOWN_EXCLUDED in scripts/make_team_zip.py."
        )


def crlf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")


def audit(zip_path: Path):
    problems = []
    with zipfile.ZipFile(zip_path) as zf:
        for name in zf.namelist():
            rel = name.split("/", 1)[1] if "/" in name else name
            haystack = name
            try:
                haystack += "\n" + zf.read(name).decode("utf-8")
            except UnicodeDecodeError:
                pass
            for pat in DENY:
                if rel in AUDIT_ACCEPTED and pat in AUDIT_ACCEPTED[rel]:
                    continue
                if re.search(pat, haystack, re.IGNORECASE if pat != r"\bNik\b" else 0):
                    problems.append(f"{name}: matches {pat}")
    if problems:
        zip_path.unlink()
        sys.exit("ERROR: private content found, zip deleted:\n  " + "\n  ".join(problems))


def main():
    files = collect()
    check_nothing_unclassified(files)

    launcher = ROOT / LAUNCHER_SRC
    if not launcher.exists():
        sys.exit(f"ERROR: {LAUNCHER_SRC} is missing")

    guides = sorted(
        g for g in (ROOT / "docs" / "team").glob("*.docx") if not g.name.startswith("~$")
    )

    out = ROOT.parent / f"{TOOL}_{date.today().isoformat()}.zip"
    names = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in sorted(files):
            if rel == "packs/active_pack.json":
                # Your own active topic may not be one that ships, so the
                # zip always starts on the topic it contains.
                zf.writestr(f"{TOOL}/{rel}", json.dumps({"active": SHIPPED_PACK}, indent=2))
            else:
                zf.write(files[rel], f"{TOOL}/{rel}")
            names.append(f"{TOOL}/{rel}")
        zf.writestr(f"{TOOL}/{LAUNCHER_IN_ZIP}", crlf(launcher.read_bytes()))
        names.append(f"{TOOL}/{LAUNCHER_IN_ZIP}")
        for g in guides:
            zf.write(g, f"{TOOL}/Guides/{g.name}")
            names.append(f"{TOOL}/Guides/{g.name}")

    audit(out)

    if "--list" in sys.argv:
        print("\n".join(sorted(names)))
    print(f"Zip:   {out}")
    print(f"Files: {len(names)}")


if __name__ == "__main__":
    main()
