"""Self-update: downloads the latest app code from GitHub and copies it over this folder.

Never touches: data/ (your autopilot history), upstox_token.txt (your token), run.bat.
If anything fails (offline etc.) it just continues with the version you already have.
"""
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

URL = "https://github.com/growwithinfinity/orb-platform/archive/refs/heads/main.zip"
KEEP = ("data/", "cloud_state/", "upstox_token.txt", "run.bat", ".git", ".github")


def apply_zip(blob: bytes, dest: Path) -> list[str]:
    changed = []
    dest = dest.resolve()
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        root = z.namelist()[0].split("/")[0] + "/"
        for m in z.infolist():
            if m.is_dir() or not m.filename.startswith(root):
                continue
            rel = m.filename[len(root):]
            if not rel or rel.startswith(KEEP) or rel in KEEP:
                continue
            target = (dest / rel).resolve()
            if dest not in target.parents:                      # refuse anything that would leave this folder
                continue
            data = z.read(m)
            if target.exists() and target.read_bytes() == data:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            changed.append(rel)
    return changed


def main() -> int:
    try:
        with urllib.request.urlopen(URL, timeout=25) as r:
            blob = r.read()
        changed = apply_zip(blob, Path(__file__).parent)
        print(f"Updated {len(changed)} file(s)." if changed else "Already up to date.")
    except Exception as e:                                       # offline, repo private, etc.
        print(f"Could not check for updates ({type(e).__name__}). Using the current version.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
