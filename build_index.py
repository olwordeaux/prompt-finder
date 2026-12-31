import argparse
import csv
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

csv.field_size_limit(10_000_000)

REPOS = [
    ("prompts.chat", "CC0-1.0"),
    ("Fabric", "MIT"),
    ("ultimate-prompt-library", "MIT"),
    ("prompt-library", "MIT"),
    ("useful-ai-prompts", "MIT"),
    ("promptstack", "MIT"),
    ("prompt-catalog", "MIT"),
    ("ai-prompts", "Apache-2.0"),
    ("awesome-copilot", "MIT (check per-skill LICENSE)"),
    ("superpowers", "MIT"),
    ("scientific-agent-skills", "MIT (tool licenses vary)"),
    ("AI-Research-SKILLs", "MIT"),
]

SKIP_FILENAMES = {
    "readme.md",
    "license.md",
    "contributing.md",
    "changelog.md",
    "code_of_conduct.md",
    "security.md",
    "agents.md",
    "claude.md",
    "gemini.md",
    "prompts.md",
    "summary.md",
    "index.md",
    "todo.md",
}

SKIP_DIRS = {
    ".git",
    ".github",
    "node_modules",
    "tests",
    "scripts",
    "references",
    "__pycache__",
}

VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}|\$\{\s*([a-zA-Z0-9_.-]+)\s*\}")


def strip_frontmatter(text: str):
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, text
    meta = {}
    for line in text[4:end].splitlines():
        if ":" in line and not line.startswith((" ", "\t", "-")):
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip().strip("\"'")
    return meta, text[end + 5 :].lstrip()


def extract_heading(body: str):
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("# "):
            return s[2:].strip()
        if s:
            break
    return ""


def parse_yaml_prompt(raw: str, fallback_title: str):
    """Lightweight YAML prompt field extractor with zero external dependencies."""
    title = fallback_title
    desc = ""
    category = ""
    lines = raw.splitlines()
    prompt_lines = []
    in_prompt_block = False
    block_indent = 0

    for line in lines:
        if in_prompt_block:
            if not line.strip():
                prompt_lines.append("")
                continue
            indent = len(line) - len(line.lstrip())
            if indent >= block_indent:
                prompt_lines.append(line[block_indent:])
                continue
            in_prompt_block = False

        m = re.match(
            r"^(title|name|description|category|prompt|template|system_prompt)\s*:\s*(.*)$",
            line.strip(),
        )
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip()
        if key in ("title", "name") and val:
            title = val.strip("\"'")
        elif key == "description" and val:
            desc = val.strip("\"'")
        elif key == "category" and val:
            category = val.strip("\"'")
        elif key in ("prompt", "template", "system_prompt"):
            if val in ("|", "|-", ">", ">-"):
                in_prompt_block = True
                block_indent = 2
            elif val:
                prompt_lines.append(val.strip("\"'"))

    body = "\n".join(prompt_lines).strip() or raw.strip()
    return title, desc, category, body


def infer_category(repo: str, title: str, path_str: str, body: str) -> str:
    if repo == "scientific-agent-skills" or repo == "AI-Research-SKILLs":
        return "Research & Science"
    if repo in ("awesome-copilot", "superpowers"):
        return "Coding & Dev"

    haystack = f"{path_str} {title} {body[:400]}".lower()

    if any(
        w in haystack
        for w in (
            "sql",
            "pandas",
            "data analysis",
            "dataset",
            "statistics",
            "analytics",
            "csv",
            "excel",
            "chart",
            "visualization",
        )
    ):
        return "Data & Analytics"
    if any(
        w in haystack
        for w in (
            "research",
            "paper",
            "academic",
            "citation",
            "literature",
            "scientific",
            "hypothesis",
            "arxiv",
            "experiment",
        )
    ):
        return "Research & Science"
    if any(
        w in haystack
        for w in (
            "code",
            "python",
            "javascript",
            "typescript",
            "debug",
            "refactor",
            "git",
            "api",
            "docker",
            "kubernetes",
            "software",
            "test",
            "regex",
            "linux",
            "devops",
            "security",
            "architecture",
        )
    ):
        return "Coding & Dev"
    if any(
        w in haystack
        for w in (
            "write",
            "essay",
            "blog",
            "email",
            "edit",
            "proofread",
            "copywriting",
            "story",
            "summarize",
            "summary",
            "grammar",
            "rewrite",
            "tone",
        )
    ):
        return "Writing & Editing"
    if any(
        w in haystack
        for w in (
            "resume",
            "cover letter",
            "interview",
            "marketing",
            "sales",
            "product",
            "startup",
            "finance",
            "business",
            "strategy",
            "meeting",
        )
    ):
        return "Business & Career"
    if any(
        w in haystack
        for w in (
            "study",
            "learn",
            "teach",
            "explain",
            "coach",
            "flashcard",
            "productivity",
            "habit",
            "plan",
            "decision",
        )
    ):
        return "Productivity & Learning"
    return "General & Roleplay"


def extract_vars(text: str):
    seen = []
    for m in VAR_RE.finditer(text):
        v = m.group(1) or m.group(2)
        if v and v not in seen:
            seen.append(v)
    return seen


def clean_title(raw_title: str) -> str:
    t = raw_title.replace("_", " ").replace("-", " ").strip()
    if t.islower():
        t = t.title()
    return t


def build_items(vault_dir: Path):
    raw_items = []

    for repo, license_name in REPOS:
        repo_dir = vault_dir / repo
        if not repo_dir.is_dir():
            print(f"[warn] Missing repo folder: {repo_dir}")
            continue

        # 1. prompts.chat CSV
        if repo == "prompts.chat":
            csv_path = repo_dir / "prompts.csv"
            if csv_path.exists():
                with csv_path.open(newline="", encoding="utf-8", errors="replace") as f:
                    for row in csv.DictReader(f):
                        act = (row.get("act") or "").strip()
                        prompt = (row.get("prompt") or "").strip()
                        if act and len(prompt) >= 25:
                            raw_items.append(
                                {
                                    "repo": repo,
                                    "license": license_name,
                                    "kind": "chat",
                                    "title": act,
                                    "description": "",
                                    "category": infer_category(
                                        repo, act, "prompts.csv", prompt
                                    ),
                                    "body": prompt,
                                    "path": "prompts.csv",
                                }
                            )
            continue

        # 2. Fabric patterns
        if repo == "Fabric":
            for sys_md in sorted((repo_dir / "data" / "patterns").glob("*/system.md")):
                body = sys_md.read_text(encoding="utf-8", errors="replace").strip()
                if len(body) < 25:
                    continue
                slug = sys_md.parent.name
                title = clean_title(slug)
                rel = sys_md.relative_to(repo_dir).as_posix()
                raw_items.append(
                    {
                        "repo": repo,
                        "license": license_name,
                        "kind": "chat",
                        "title": title,
                        "description": f"Fabric pattern ({slug})",
                        "category": infer_category(repo, title, rel, body),
                        "body": body,
                        "path": rel,
                    }
                )
            continue

        # 3. Markdown & YAML across remaining repos
        for p in sorted(repo_dir.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(repo_dir).as_posix()
            parts_set = set(p.relative_to(repo_dir).parts[:-1])
            if parts_set & SKIP_DIRS:
                continue

            name_lower = p.name.lower()
            if name_lower in SKIP_FILENAMES:
                continue

            # Keep English subset of bilingual ultimate-prompt-library
            if repo == "ultimate-prompt-library" and not rel.startswith("prompts/en/"):
                continue

            ext = p.suffix.lower()
            if ext not in {".md", ".yaml", ".yml"}:
                continue

            raw = p.read_text(encoding="utf-8", errors="replace").strip()
            if len(raw) < 25:
                continue

            if ext == ".md":
                meta, body = strip_frontmatter(raw)
                if len(body) < 25:
                    continue
                fallback = p.parent.name if name_lower == "skill.md" else p.stem
                title = (
                    meta.get("name")
                    or meta.get("title")
                    or extract_heading(body)
                    or clean_title(fallback)
                )
                desc = meta.get("description") or ""
                is_skill = (
                    name_lower == "skill.md"
                    or name_lower.endswith((".agent.md", ".instructions.md"))
                    or repo
                    in (
                        "awesome-copilot",
                        "superpowers",
                        "scientific-agent-skills",
                        "AI-Research-SKILLs",
                    )
                )
                kind = "skill" if is_skill else "chat"
                cat = infer_category(repo, title, rel, body)
            else:
                if repo != "prompt-catalog" or not rel.startswith("prompts/"):
                    continue
                title, desc, _, body = parse_yaml_prompt(raw, clean_title(p.stem))
                if len(body) < 25:
                    continue
                kind = "chat"
                cat = infer_category(repo, title, rel, body)

            raw_items.append(
                {
                    "repo": repo,
                    "license": license_name,
                    "kind": kind,
                    "title": title[:140],
                    "description": desc[:240],
                    "category": cat,
                    "body": body,
                    "path": rel,
                }
            )

    # Deduplicate by normalized body text
    seen_hashes = set()
    deduped = []
    for item in raw_items:
        norm = re.sub(r"\s+", " ", item["body"].lower()).strip()
        h = hashlib.sha256(norm.encode("utf-8")).hexdigest()
        if h in seen_hashes:
            continue
        seen_hashes.add(h)
        item["id"] = h[:12]
        item["vars"] = extract_vars(item["body"])
        deduped.append(item)

    return deduped


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--vault", required=True, help="Directory containing cloned repos"
    )
    parser.add_argument("--out", default="site/prompts.json", help="Output JSON path")
    parser.add_argument(
        "--template", default="site/index.html", help="HTML template path"
    )
    parser.add_argument(
        "--offline", default="", help="Optional standalone offline HTML output path"
    )
    args = parser.parse_args()

    items = build_items(Path(args.vault))
    payload = {
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "count": len(items),
        "items": items,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    out_path.write_text(out_json, encoding="utf-8")
    print(f"Wrote {len(items)} unique prompts/skills to {out_path}")

    if args.offline:
        tpl_path = Path(args.template)
        html = tpl_path.read_text(encoding="utf-8")
        safe_json = out_json.replace("</", "<\\/")
        embed = f"<script>window.__EMBEDDED_PROMPTS__={safe_json};</script>\n"
        offline_html = html.replace("<!--OFFLINE_EMBED-->", embed)
        offline_path = Path(args.offline)
        offline_path.write_text(offline_html, encoding="utf-8")
        print(f"Wrote standalone offline HTML to {offline_path}")


if __name__ == "__main__":
    main()
