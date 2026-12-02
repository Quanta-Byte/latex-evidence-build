#!/usr/bin/env python3
"""Static, deterministic preflight for a small LaTeX source project.

This is intentionally a regex-based audit, not a TeX parser or a scientific
correctness checker. It supports common braced commands and reports dynamic or
unsupported constructs as review items rather than claiming complete coverage.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

TEX_SUFFIXES = (".tex", ".ltx")
GRAPHIC_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg")
SKIP_DIRS = {".git", ".svn", ".hg", "node_modules", "build", "out", "output", "__pycache__"}

INPUT_RE = re.compile(r"\\(?:input|include)\s*\{([^{}]+)\}")
GRAPHICS_RE = re.compile(r"\\includegraphics(?:\s*\[[^\]]*\])?\s*\{([^{}]+)\}")
GRAPHICSPATH_RE = re.compile(r"\\graphicspath\s*\{((?:[^{}]*\{[^{}]*\})+[^{}]*)\}")
BIB_RE = re.compile(r"\\bibliography\s*\{([^{}]+)\}")
ADDBIB_RE = re.compile(r"\\addbibresource(?:\s*\[[^\]]*\])?\s*\{([^{}]+)\}")
LABEL_RE = re.compile(r"\\label\s*\{([^{}]+)\}")
REF_RE = re.compile(r"\\(?:ref|eqref|pageref|autoref|vref|fref|cref|Cref)\s*\{([^{}]+)\}")
CITE_RE = re.compile(
    r"\\(?:[A-Za-z]*cite[A-Za-z]*|nocite)\*?(?:\s*\[[^\]]*\]){0,2}\s*\{([^{}]+)\}",
    re.IGNORECASE,
)
BIBITEM_RE = re.compile(r"\\bibitem(?:\s*\[[^\]]*\])?\s*\{([^{}]+)\}")
BIBENTRY_RE = re.compile(r"@\w+\s*[{(]\s*([^,\s]+)\s*,")
PLACEHOLDER_RE = re.compile(
    r"\b(?:TODO|TBD|FIXME|XXX|PLACEHOLDER)\b|\\missingfigure\b|待补充|待确认|此处插入",
    re.IGNORECASE,
)
CLASS_RE = re.compile(r"\\documentclass(?:\s*\[[^\]]*\])?\s*\{([^{}]+)\}")


class AuditInputError(RuntimeError):
    """Raised when the source project cannot be identified unambiguously."""


def strip_comments(text: str) -> str:
    """Remove unescaped TeX comments while retaining line positions."""
    output: List[str] = []
    for line in text.splitlines(keepends=True):
        cut: Optional[int] = None
        for index, char in enumerate(line):
            if char != "%":
                continue
            backslashes = 0
            cursor = index - 1
            while cursor >= 0 and line[cursor] == "\\":
                backslashes += 1
                cursor -= 1
            if backslashes % 2 == 0:
                cut = index
                break
        if cut is None:
            output.append(line)
        else:
            ending = "\n" if line.endswith("\n") else ""
            output.append(line[:cut] + ending)
    return "".join(output)


def line_number(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def relative_name(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def discover_tex_files(root: Path) -> List[Path]:
    files: List[Path] = []
    for path in root.rglob("*.tex"):
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts[:-1]):
            continue
        if path.is_file():
            files.append(path)
    return sorted(files)


def select_main(root: Path, main: Optional[str]) -> Path:
    if main:
        candidate = Path(main)
        if not candidate.is_absolute():
            candidate = root / candidate
        candidate = candidate.resolve()
        if not candidate.is_file():
            raise AuditInputError(f"Main file does not exist: {candidate}")
        return candidate

    candidates = []
    for path in discover_tex_files(root):
        text = strip_comments(path.read_text(encoding="utf-8-sig", errors="replace"))
        if re.search(r"\\documentclass\b", text):
            candidates.append(path)
    if len(candidates) == 1:
        return candidates[0].resolve()
    if not candidates:
        raise AuditInputError("No .tex file containing \\documentclass was found; pass --main")
    names = ", ".join(relative_name(path, root) for path in candidates[:20])
    raise AuditInputError(f"Multiple main-file candidates; pass --main explicitly: {names}")


def split_keys(raw: str) -> Iterable[str]:
    for key in raw.split(","):
        key = key.strip()
        if key and key != "*":
            yield key


def existing_with_suffix(base: Path, suffixes: Sequence[str]) -> Optional[Path]:
    if base.is_file():
        return base.resolve()
    if base.suffix:
        return None
    for suffix in suffixes:
        candidate = base.with_suffix(suffix)
        if candidate.is_file():
            return candidate.resolve()
    return None


def candidate_bases(raw: str, current: Path, root: Path) -> List[Path]:
    value = raw.strip().replace("\\string", "")
    path = Path(value)
    if path.is_absolute():
        return [path]
    bases = [current.parent / path, root / path]
    unique: List[Path] = []
    for base in bases:
        if base not in unique:
            unique.append(base)
    return unique


def resolve_existing(raw: str, current: Path, root: Path, suffixes: Sequence[str]) -> Optional[Path]:
    for base in candidate_bases(raw, current, root):
        found = existing_with_suffix(base, suffixes)
        if found is not None:
            return found
    return None


def dynamic_path(raw: str) -> bool:
    return "\\" in raw or "${" in raw or "}" in raw


def audit(root: Path, main_path: Path) -> Dict[str, object]:
    root = root.resolve()
    main_path = main_path.resolve()
    issues: List[Dict[str, object]] = []
    source_texts: Dict[Path, str] = {}
    bibliography_files: Set[Path] = set()
    graphics_files: Set[Path] = set()
    includes: List[str] = []
    graphic_paths: List[Path] = [root]
    queue: List[Path] = [main_path]

    def add_issue(severity: str, code: str, message: str, path: Optional[Path] = None, line: Optional[int] = None) -> None:
        item: Dict[str, object] = {"severity": severity, "code": code, "message": message}
        if path is not None:
            item["file"] = relative_name(path, root)
        if line is not None:
            item["line"] = line
        issues.append(item)

    while queue:
        current = queue.pop(0)
        current = current.resolve()
        if current in source_texts:
            continue
        try:
            raw_text = current.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as exc:
            add_issue("error", "unreadable_source", str(exc), current)
            continue
        text = strip_comments(raw_text)
        source_texts[current] = text
        if "\ufffd" in raw_text:
            add_issue("warning", "utf8_replacement", "File contains bytes that could not be decoded as UTF-8", current)

        for match in GRAPHICSPATH_RE.finditer(text):
            for raw_dir in re.findall(r"\{([^{}]*)\}", match.group(1)):
                if raw_dir and not dynamic_path(raw_dir):
                    graphic_paths.append((root / raw_dir).resolve())

        for match in INPUT_RE.finditer(text):
            raw = match.group(1).strip()
            if dynamic_path(raw):
                add_issue("warning", "dynamic_include", f"Cannot statically resolve dynamic include: {raw}", current, line_number(text, match.start()))
                continue
            resolved = resolve_existing(raw, current, root, TEX_SUFFIXES)
            includes.append(raw)
            if resolved is None:
                add_issue("error", "missing_include", f"Included TeX file not found: {raw}", current, line_number(text, match.start()))
            else:
                queue.append(resolved)

        for match in GRAPHICS_RE.finditer(text):
            raw = match.group(1).strip()
            if dynamic_path(raw):
                add_issue("warning", "dynamic_graphic", f"Cannot statically resolve dynamic graphic: {raw}", current, line_number(text, match.start()))
                continue
            resolved = resolve_existing(raw, current, root, GRAPHIC_SUFFIXES)
            if resolved is None:
                for graphics_root in graphic_paths:
                    resolved = resolve_existing(raw, graphics_root / "dummy.tex", root, GRAPHIC_SUFFIXES)
                    if resolved is not None:
                        break
            if resolved is None:
                add_issue("error", "missing_graphic", f"Graphics file not found: {raw}", current, line_number(text, match.start()))
            else:
                graphics_files.add(resolved)

        bib_matches: List[Tuple[re.Match[str], str, bool]] = []
        bib_matches.extend((match, match.group(1), True) for match in BIB_RE.finditer(text))
        bib_matches.extend((match, match.group(1), False) for match in ADDBIB_RE.finditer(text))
        for match, raw_group, may_omit_suffix in bib_matches:
            for raw in split_keys(raw_group):
                if dynamic_path(raw):
                    add_issue("warning", "dynamic_bibliography", f"Cannot statically resolve bibliography: {raw}", current, line_number(text, match.start()))
                    continue
                suffixes = (".bib",) if may_omit_suffix or not Path(raw).suffix else ("",)
                resolved = resolve_existing(raw, current, root, suffixes)
                if resolved is None:
                    add_issue("error", "missing_bibliography", f"Bibliography file not found: {raw}", current, line_number(text, match.start()))
                else:
                    bibliography_files.add(resolved)

    all_text = "\n".join(source_texts.values())
    labels: Dict[str, List[Tuple[Path, int]]] = {}
    references: List[Tuple[str, Path, int]] = []
    citations: List[Tuple[str, Path, int]] = []

    for path, text in source_texts.items():
        for match in LABEL_RE.finditer(text):
            labels.setdefault(match.group(1).strip(), []).append((path, line_number(text, match.start())))
        for match in REF_RE.finditer(text):
            for key in split_keys(match.group(1)):
                references.append((key, path, line_number(text, match.start())))
        for match in CITE_RE.finditer(text):
            for key in split_keys(match.group(1)):
                citations.append((key, path, line_number(text, match.start())))
        for match in PLACEHOLDER_RE.finditer(text):
            add_issue("warning", "placeholder", f"Review required placeholder: {match.group(0)}", path, line_number(text, match.start()))

    for label, locations in labels.items():
        if not label:
            add_issue("error", "empty_label", "Empty \\label is not valid")
        elif len(locations) > 1:
            path, line = locations[1]
            add_issue("error", "duplicate_label", f"Duplicate label {label!r}; first defined at {relative_name(locations[0][0], root)}:{locations[0][1]}", path, line)

    has_external_labels = "\\externaldocument" in all_text
    for key, path, line in references:
        if key not in labels:
            severity = "warning" if has_external_labels else "error"
            add_issue(severity, "undefined_reference", f"Reference key not defined in scanned sources: {key}", path, line)

    bib_keys: Set[str] = set()
    for path in bibliography_files:
        text = strip_comments(path.read_text(encoding="utf-8-sig", errors="replace"))
        bib_keys.update(match.group(1).strip() for match in BIBENTRY_RE.finditer(text))
    for path, text in source_texts.items():
        if path.suffix.lower() == ".bbl":
            bib_keys.update(match.group(1).strip() for match in BIBITEM_RE.finditer(text))

    if citations and not bibliography_files and not bib_keys:
        add_issue("warning", "bibliography_not_scanned", "Citation keys could not be checked because no local .bib or loaded .bbl was found")
    elif bib_keys or bibliography_files:
        for key, path, line in citations:
            if key not in bib_keys:
                add_issue("error", "missing_citation", f"Citation key absent from scanned bibliography: {key}", path, line)

    error_count = sum(issue["severity"] == "error" for issue in issues)
    warning_count = sum(issue["severity"] == "warning" for issue in issues)
    status = "failed" if error_count else ("passed_with_warnings" if warning_count else "passed")
    return {
        "schema_version": 1,
        "status": status,
        "root": root.as_posix(),
        "main": relative_name(main_path, root),
        "document_classes": CLASS_RE.findall(source_texts.get(main_path, "")),
        "source_files": [relative_name(path, root) for path in sorted(source_texts)],
        "bibliography_files": [relative_name(path, root) for path in sorted(bibliography_files)],
        "graphics_files": [relative_name(path, root) for path in sorted(graphics_files)],
        "includes": sorted(set(includes)),
        "counts": {
            "source_files": len(source_texts),
            "labels": len(labels),
            "references": len(references),
            "citations": len(citations),
            "bibliography_keys": len(bib_keys),
            "errors": error_count,
            "warnings": warning_count,
        },
        "issues": issues,
        "limitations": [
            "Regex audit only; macro-expanded paths and non-braced commands are not fully parsed.",
            "Static checks do not establish scientific fidelity or successful compilation.",
        ],
    }


def write_report(report: Dict[str, object], output: Optional[Path]) -> None:
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(payload, encoding="utf-8")
    sys.stdout.write(payload)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="Project root containing the LaTeX source")
    parser.add_argument("--main", help="Main .tex path, absolute or relative to --root")
    parser.add_argument("--out", type=Path, help="Optional JSON report path")
    args = parser.parse_args(argv)
    root = Path(args.root).expanduser().resolve()
    try:
        if not root.is_dir():
            raise AuditInputError(f"Project root is not a directory: {root}")
        main_path = select_main(root, args.main)
        report = audit(root, main_path)
    except AuditInputError as exc:
        parser.exit(2, f"latex_audit: {exc}\n")
    write_report(report, args.out)
    return 1 if report["status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
