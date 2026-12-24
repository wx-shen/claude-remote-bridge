"""Build a session-only skill bundle from selected Mac documentation."""

import base64
import gzip
import json
from pathlib import Path

ROOT = Path.home() / ".agents/skills"
NAMES = (
    "humanizer-zh",
    "web-design-guidelines",
    "writing-guidelines",
    "vercel-composition-patterns",
    "vercel-react-best-practices",
    "vercel-react-native-skills",
    "vercel-react-view-transitions",
    "magicpath",
)


def bundle(services):
    plugins = Path(__file__).resolve().parents[1]
    docs = {}
    if "mac-orca" in services:
        docs["orca-agent-dispatch/SKILL.md"] = (plugins / "orca/SKILL.md").read_text()
    from runtime.settings import OPTIONS

    for name in NAMES:
        if name in OPTIONS.get("disabledSkills", []):
            continue
        src = (ROOT / name).resolve()
        if not (src / "SKILL.md").is_file():
            continue
        for p in sorted(src.rglob("*.md")):
            rel = p.relative_to(src)
            if (
                p.is_symlink()
                or any(x.startswith(".") for x in rel.parts)
                or not p.resolve().is_relative_to(src)
            ):
                continue
            text = p.read_text(encoding="utf8")
            if rel.as_posix() == "SKILL.md":
                header, sep, body = text[4:].partition("\n---")
                if not text.startswith("---\n") or not sep:
                    continue
                if name == "magicpath":
                    body = "使用 mcp__magicpath__ 工具。\n" + body
                text = "---\n" + header + "\n---\n" + body
            docs[name + "/" + rel.as_posix()] = text
    return base64.b64encode(
        gzip.compress(json.dumps(docs, ensure_ascii=False).encode(), mtime=0)
    ).decode()
