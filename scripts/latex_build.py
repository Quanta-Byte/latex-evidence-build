#!/usr/bin/env python3
"""Build a LaTeX project with one bounded strategy and a structured log report.

The script uses only Python's standard library. It does not install TeX tools,
change source files, switch engines after a source failure, or treat an existing
PDF as proof of a successful current build.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

SKIP_DIRS = {".git", ".svn", ".hg", "node_modules", "build", "out", "output", "__pycache__"}
FILE_LINE_RE = re.compile(
    r"^((?:[A-Za-z]:)?[^:\n]+?\.(?:tex|ltx|sty|cls|def|cfg|clo|ldf|bbx|cbx|bst|bib)):(\d+):\s*(.*)$",
    re.IGNORECASE,
)
MISSING_FILE_RE = re.compile(r"File [`']([^'\n]+)'? not found", re.IGNORECASE)


class BuildInputError(RuntimeError):
    """Raised for invalid project arguments before a compiler is started."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def strip_comments(text: str) -> str:
    output: List[str] = []
    for line in text.splitlines(keepends=True):
        cut: Optional[int] = None
        for index, char in enumerate(line):
            if char != "%":
                continue
            slashes = 0
            cursor = index - 1
            while cursor >= 0 and line[cursor] == "\\":
                slashes += 1
                cursor -= 1
            if slashes % 2 == 0:
                cut = index
                break
        output.append(line if cut is None else line[:cut] + ("\n" if line.endswith("\n") else ""))
    return "".join(output)


def select_main(root: Path, main: Optional[str]) -> Path:
    if main:
        candidate = Path(main)
        if not candidate.is_absolute():
            candidate = root / candidate
        candidate = candidate.resolve()
        if not candidate.is_file():
            raise BuildInputError(f"Main file does not exist: {candidate}")
        return candidate
    candidates: List[Path] = []
    for path in sorted(root.rglob("*.tex")):
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts[:-1]) or not path.is_file():
            continue
        text = strip_comments(path.read_text(encoding="utf-8-sig", errors="replace"))
        if re.search(r"\\documentclass\b", text):
            candidates.append(path.resolve())
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise BuildInputError("No .tex file containing \\documentclass was found; pass --main")
    names = ", ".join(path.relative_to(root).as_posix() for path in candidates[:20])
    raise BuildInputError(f"Multiple main-file candidates; pass --main explicitly: {names}")


def infer_tex_engine(root: Path) -> str:
    text_parts: List[str] = []
    for pattern in ("*.tex", "*.sty", "*.cls"):
        for path in root.rglob(pattern):
            if any(part in SKIP_DIRS for part in path.relative_to(root).parts[:-1]):
                continue
            if path.is_file() and path.stat().st_size <= 2_000_000:
                text_parts.append(strip_comments(path.read_text(encoding="utf-8-sig", errors="replace")))
    text = "\n".join(text_parts)
    if re.search(r"\\(?:usepackage|RequirePackage)(?:\s*\[[^\]]*\])?\s*\{[^}]*(?:luatexja|luacode|luaotfload)", text):
        return "lualatex"
    if re.search(r"(?:\\documentclass(?:\s*\[[^\]]*\])?\s*\{[^}]*ctex)|(?:\\(?:usepackage|RequirePackage)(?:\s*\[[^\]]*\])?\s*\{[^}]*(?:ctex|fontspec|unicode-math|xeCJK))", text):
        return "xelatex"
    return "pdflatex"


def tool_version(executable: str) -> str:
    try:
        result = subprocess.run(
            [executable, "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
        first = result.stdout.splitlines()[0] if result.stdout.splitlines() else "version unavailable"
        return first.strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"version unavailable: {exc}"


def parse_log(log_path: Path) -> List[Dict[str, object]]:
    if not log_path.is_file():
        return []
    text = log_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    events: List[Dict[str, object]] = []
    seen = set()

    def add(severity: str, code: str, message: str, line: int, source_file: Optional[str] = None, source_line: Optional[int] = None) -> None:
        clean = " ".join(message.strip().split())
        if not clean:
            clean = code
        key = (severity, code, clean, source_file, source_line)
        if key in seen:
            return
        seen.add(key)
        event: Dict[str, object] = {
            "severity": severity,
            "code": code,
            "message": clean[:2000],
            "log_line": line,
        }
        if source_file:
            event["file"] = source_file
        if source_line is not None:
            event["source_line"] = source_line
        events.append(event)

    for index, line in enumerate(lines):
        line_no = index + 1
        file_line = FILE_LINE_RE.match(line)
        if file_line:
            message = file_line.group(3)
            add("error", "file_line_error", message, line_no, file_line.group(1), int(file_line.group(2)))
            if "not found" in message.lower():
                add("error", "missing_file", message, line_no, file_line.group(1), int(file_line.group(2)))
            continue
        stripped = line.strip()
        if stripped.startswith("!"):
            code = "tex_error"
            if "not found" in stripped.lower():
                code = "missing_file"
            elif "emergency stop" in stripped.lower():
                code = "emergency_stop"
            context = " ".join(lines[index : min(index + 3, len(lines))])
            add("error", code, context, line_no)
            match = MISSING_FILE_RE.search(stripped)
            if match:
                add("error", "missing_dependency", f"Missing dependency: {match.group(1)}", line_no)
        lower = stripped.lower()
        if "fatal error" in lower and not stripped.startswith("!"):
            add("error", "fatal_error", stripped, line_no)
        if "warning:" in lower:
            code = "latex_warning"
            if "citation" in lower and "undefined" in lower:
                code = "undefined_citation"
            elif "reference" in lower and "undefined" in lower:
                code = "undefined_reference"
            elif "rerun" in lower:
                code = "rerun_required"
            context = stripped
            if index + 1 < len(lines) and lines[index + 1].startswith("    "):
                context += " " + lines[index + 1].strip()
            add("warning", code, context, line_no)
        if "undefined references" in lower and "warning" not in lower:
            add("warning", "undefined_reference", stripped, line_no)
        if "label(s) may have changed" in lower or "rerun to get" in lower:
            add("warning", "rerun_required", stripped, line_no)
        if stripped.startswith("Overfull \\hbox") or stripped.startswith("Overfull \\vbox"):
            add("warning", "overfull_box", stripped, line_no)
        elif stripped.startswith("Underfull \\hbox") or stripped.startswith("Underfull \\vbox"):
            add("warning", "underfull_box", stripped, line_no)

    if len(events) > 200:
        # Never discard an event that can change the final build status. Trim
        # cosmetic events first, even when they appeared earlier in the log.
        critical_codes = {"undefined_reference", "undefined_citation", "rerun_required"}
        critical = [event for event in events if event["severity"] == "error" or event["code"] in critical_codes]
        cosmetic = [event for event in events if event not in critical]
        retained = critical + cosmetic[: max(0, 199 - len(critical))]
        omitted = len(events) - len(retained)
        retained.sort(key=lambda event: int(event.get("log_line", 0)))
        events = retained
        events.append({"severity": "warning", "code": "events_truncated", "message": f"{omitted} additional non-critical log events omitted", "log_line": 0})
    return events


def needs_rerun(events: Sequence[Dict[str, object]]) -> bool:
    return any(event["code"] in {"rerun_required", "undefined_reference", "undefined_citation"} for event in events)


def file_digest(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Builder:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.root = Path(args.root).expanduser().resolve()
        self.out_dir = Path(args.out_dir).expanduser().resolve()
        self.report_path = Path(args.report).expanduser().resolve() if args.report else self.out_dir / "build-report.json"
        self.started = utc_now()
        self.start_monotonic = time.monotonic()
        self.commands: List[Dict[str, object]] = []
        self.events: List[Dict[str, object]] = []
        self.stdout_path = self.out_dir / "build-stdout.log"
        self.main: Optional[Path] = None
        self.engine: Optional[str] = None
        self.tex_engine: Optional[str] = None
        self.version: Optional[str] = None
        self.pdf: Optional[Path] = None
        self.log: Optional[Path] = None
        self.status = "failed"
        self.failure: Optional[str] = None

    def base_report(self) -> Dict[str, object]:
        return {
            "schema_version": 1,
            "status": self.status,
            "started_at": self.started,
            "finished_at": utc_now(),
            "duration_seconds": round(time.monotonic() - self.start_monotonic, 3),
            "root": self.root.as_posix(),
            "main": self.main.as_posix() if self.main else self.args.main,
            "main_sha256": file_digest(self.main) if self.main else None,
            "engine": self.engine,
            "tex_engine": self.tex_engine,
            "engine_version": self.version,
            "pdf": self.pdf.as_posix() if self.pdf else None,
            "pdf_sha256": file_digest(self.pdf) if self.pdf and self.pdf.is_file() else None,
            "pdf_bytes": self.pdf.stat().st_size if self.pdf and self.pdf.is_file() else 0,
            "log": self.log.as_posix() if self.log else None,
            "stdout_log": self.stdout_path.as_posix(),
            "commands": self.commands,
            "events": self.events,
            "failure": self.failure,
        }

    def write_report(self) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.report_path.parent.mkdir(parents=True, exist_ok=True)
        self.report_path.write_text(json.dumps(self.base_report(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def add_event(self, severity: str, code: str, message: str) -> None:
        self.events.append({"severity": severity, "code": code, "message": message})

    def run(self, argv: Sequence[str], cwd: Path, role: str) -> subprocess.CompletedProcess[str]:
        started = time.monotonic()
        record: Dict[str, object] = {
            "role": role,
            "argv": list(argv),
            "cwd": cwd.as_posix(),
            "started_at": utc_now(),
        }
        env = os.environ.copy()
        env["max_print_line"] = "10000"
        try:
            completed = subprocess.run(
                list(argv),
                cwd=str(cwd),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.args.timeout,
                check=False,
            )
            output = completed.stdout or ""
            record["exit_code"] = completed.returncode
            record["duration_seconds"] = round(time.monotonic() - started, 3)
            self.commands.append(record)
            with self.stdout_path.open("a", encoding="utf-8") as stream:
                stream.write(f"\n--- {role}: {' '.join(argv)} ---\n{output}\n")
            return completed
        except subprocess.TimeoutExpired as exc:
            output = exc.stdout or ""
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            record.update({"exit_code": None, "timed_out": True, "duration_seconds": round(time.monotonic() - started, 3)})
            self.commands.append(record)
            with self.stdout_path.open("a", encoding="utf-8") as stream:
                stream.write(f"\n--- {role} TIMEOUT: {' '.join(argv)} ---\n{output}\n")
            self.add_event("error", "timeout", f"{role} exceeded {self.args.timeout} seconds")
            return subprocess.CompletedProcess(list(argv), 124, output, "")
        except OSError as exc:
            record.update({"exit_code": None, "os_error": str(exc), "duration_seconds": round(time.monotonic() - started, 3)})
            self.commands.append(record)
            self.add_event("error", "tool_start_failed", f"{role}: {exc}")
            return subprocess.CompletedProcess(list(argv), 127, str(exc), "")

    def choose_engine(self) -> Tuple[str, str]:
        requested = self.args.engine
        inferred = infer_tex_engine(self.root)
        tex_engine = inferred if self.args.tex_engine == "auto" else self.args.tex_engine
        if requested == "auto":
            if shutil.which("latexmk"):
                return "latexmk", tex_engine
            if shutil.which("tectonic"):
                return "tectonic", "tectonic"
            if shutil.which(tex_engine):
                return tex_engine, tex_engine
            raise BuildInputError(f"No supported TeX engine found; selected {tex_engine}, and latexmk/tectonic are unavailable")
        if requested == "latexmk":
            if not shutil.which("latexmk"):
                raise BuildInputError("latexmk was requested but is unavailable")
            return "latexmk", tex_engine
        if requested == "tectonic":
            if not shutil.which("tectonic"):
                raise BuildInputError("tectonic was requested but is unavailable")
            return "tectonic", "tectonic"
        if not shutil.which(requested):
            raise BuildInputError(f"{requested} was requested but is unavailable")
        return requested, requested

    def prepare_include_directories(self) -> None:
        """Mirror static \\include subdirectories for separate .aux writes."""
        include_re = re.compile(r"\\include\s*\{([^{}]+)\}")
        for source in sorted(self.root.rglob("*.tex")):
            if any(part in SKIP_DIRS for part in source.relative_to(self.root).parts[:-1]) or not source.is_file():
                continue
            text = strip_comments(source.read_text(encoding="utf-8-sig", errors="replace"))
            for match in include_re.finditer(text):
                raw = match.group(1).strip()
                target = Path(raw)
                if not raw or "\\" in raw or target.is_absolute() or ".." in target.parts:
                    continue
                parent = self.out_dir / target.parent
                parent.mkdir(parents=True, exist_ok=True)

    def execute(self) -> None:
        if not self.root.is_dir():
            raise BuildInputError(f"Project root is not a directory: {self.root}")
        self.main = select_main(self.root, self.args.main)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.prepare_include_directories()
        self.stdout_path.write_text("", encoding="utf-8")
        self.engine, self.tex_engine = self.choose_engine()
        executable = shutil.which(self.engine)
        if not executable:
            raise BuildInputError(f"Selected executable disappeared before launch: {self.engine}")
        self.version = tool_version(executable)
        self.pdf = self.out_dir / f"{self.main.stem}.pdf"
        self.log = self.out_dir / f"{self.main.stem}.log"

        if self.engine == "latexmk":
            self.execute_latexmk(executable)
        elif self.engine == "tectonic":
            self.execute_tectonic(executable)
        else:
            self.execute_direct(executable)
        self.finalize_status()

    def common_direct_args(self, executable: str) -> List[str]:
        assert self.main is not None
        return [
            executable,
            "-interaction=nonstopmode",
            "-halt-on-error",
            "-file-line-error",
            "-no-shell-escape",
            f"-output-directory={self.out_dir}",
            self.main.name,
        ]

    def execute_latexmk(self, executable: str) -> None:
        assert self.main is not None and self.tex_engine is not None
        engine_flag = {"pdflatex": "-pdf", "xelatex": "-pdfxe", "lualatex": "-pdflua"}[self.tex_engine]
        argv = [
            executable,
            engine_flag,
            "-interaction=nonstopmode",
            "-halt-on-error",
            "-file-line-error",
            "-no-shell-escape",
            f"-outdir={self.out_dir}",
            self.main.name,
        ]
        completed = self.run(argv, self.main.parent, "latexmk")
        self.events.extend(parse_log(self.log))
        self.final_returncode = completed.returncode

    def execute_tectonic(self, executable: str) -> None:
        assert self.main is not None
        argv = [
            executable,
            "--keep-logs",
            "--keep-intermediates",
            f"--outdir={self.out_dir}",
            self.main.name,
        ]
        completed = self.run(argv, self.main.parent, "tectonic")
        self.events.extend(parse_log(self.log))
        self.final_returncode = completed.returncode

    def execute_direct(self, executable: str) -> None:
        assert self.main is not None
        cwd = self.main.parent
        aux = self.out_dir / f"{self.main.stem}.aux"
        previous_aux: Optional[str] = None
        final_returncode = 1
        bibliography_attempted = False
        passes = 0

        for pass_number in range(1, self.args.max_passes + 1):
            completed = self.run(self.common_direct_args(executable), cwd, f"tex_pass_{pass_number}")
            passes = pass_number
            final_returncode = completed.returncode
            runtime_events = [event for event in self.events if event["code"] in {"timeout", "tool_start_failed"}]
            self.events = runtime_events + parse_log(self.log)
            if completed.returncode != 0:
                break

            if pass_number == 1 and not self.args.no_bib:
                bibliography_attempted = self.run_bibliography(aux)
                if any(event["severity"] == "error" for event in self.events):
                    final_returncode = 1
                    break

            current_aux = file_digest(aux)
            minimum_passes = 3 if bibliography_attempted else 2
            if pass_number >= minimum_passes and not needs_rerun(self.events):
                if previous_aux is not None and current_aux == previous_aux:
                    break
                if not bibliography_attempted:
                    break
            previous_aux = current_aux
        self.add_event("info", "pass_count", f"Direct engine passes executed: {passes}")
        self.final_returncode = final_returncode

    def run_bibliography(self, aux: Path) -> bool:
        assert self.main is not None
        stem = self.main.stem
        bcf = self.out_dir / f"{stem}.bcf"
        aux_text = aux.read_text(encoding="utf-8", errors="replace") if aux.is_file() else ""
        tool: Optional[str] = None
        if bcf.is_file():
            tool = "biber"
        elif "\\bibdata" in aux_text or "\\citation" in aux_text:
            tool = "bibtex"
        if tool is None:
            return False
        executable = shutil.which(tool)
        if not executable:
            self.add_event("error", "bibliography_tool_unavailable", f"{tool} is required by generated metadata but unavailable")
            return True
        env_paths = [str(self.main.parent), str(self.root)]
        old_bibinputs = os.environ.get("BIBINPUTS")
        old_bstinputs = os.environ.get("BSTINPUTS")
        os.environ["BIBINPUTS"] = os.pathsep.join(env_paths + [""] + ([old_bibinputs] if old_bibinputs else []))
        os.environ["BSTINPUTS"] = os.pathsep.join(env_paths + [""] + ([old_bstinputs] if old_bstinputs else []))
        try:
            completed = self.run([executable, stem], self.out_dir, tool)
        finally:
            if old_bibinputs is None:
                os.environ.pop("BIBINPUTS", None)
            else:
                os.environ["BIBINPUTS"] = old_bibinputs
            if old_bstinputs is None:
                os.environ.pop("BSTINPUTS", None)
            else:
                os.environ["BSTINPUTS"] = old_bstinputs
        if completed.returncode != 0:
            self.add_event("error", "bibliography_failed", f"{tool} exited with {completed.returncode}")
        return True

    def finalize_status(self) -> None:
        # Replace the events with a deduplicated snapshot of the final TeX log,
        # while retaining tool/bibliography diagnostics that are not in that log.
        log_events = parse_log(self.log)
        non_log = [event for event in self.events if event["code"] in {
            "timeout", "tool_start_failed", "bibliography_tool_unavailable", "bibliography_failed", "pass_count"
        }]
        self.events = non_log + log_events
        errors = [event for event in self.events if event["severity"] == "error"]
        unresolved = [event for event in self.events if event["code"] in {"undefined_reference", "undefined_citation", "rerun_required"}]
        warnings = [event for event in self.events if event["severity"] == "warning"]
        pdf_ok = self.pdf.is_file() and self.pdf.stat().st_size > 0 if self.pdf else False
        if self.final_returncode != 0 or errors or not pdf_ok:
            self.status = "failed"
            if errors:
                self.failure = str(errors[0]["message"])
            elif not pdf_ok:
                self.failure = "Expected nonempty PDF was not produced"
            else:
                self.failure = f"Final compiler exit code was {self.final_returncode}"
        elif unresolved:
            self.status = "partial"
            self.failure = "PDF exists but references/citations or rerun state remain unresolved"
        elif warnings:
            self.status = "passed_with_warnings"
        else:
            self.status = "passed"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="Project root")
    parser.add_argument("--main", help="Main .tex path, absolute or relative to --root")
    parser.add_argument("--out-dir", required=True, help="Build artifacts directory")
    parser.add_argument("--report", help="JSON report path; default: OUT_DIR/build-report.json")
    parser.add_argument("--engine", choices=("auto", "latexmk", "tectonic", "pdflatex", "xelatex", "lualatex"), default="auto")
    parser.add_argument("--tex-engine", choices=("auto", "pdflatex", "xelatex", "lualatex"), default="auto", help="Underlying engine for latexmk or inference override")
    parser.add_argument("--max-passes", type=int, default=4, help="Maximum direct-engine passes (2-8)")
    parser.add_argument("--timeout", type=int, default=120, help="Timeout per command in seconds")
    parser.add_argument("--no-bib", action="store_true", help="Do not run BibTeX/Biber in direct-engine mode")
    args = parser.parse_args(argv)
    if not 2 <= args.max_passes <= 8:
        parser.error("--max-passes must be between 2 and 8")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")

    builder = Builder(args)
    try:
        builder.execute()
    except BuildInputError as exc:
        builder.status = "failed"
        builder.failure = str(exc)
        builder.add_event("error", "tool_unavailable" if "unavailable" in str(exc) or "No supported" in str(exc) else "invalid_input", str(exc))
    except Exception as exc:  # Preserve a diagnostic report on unexpected failures.
        builder.status = "failed"
        builder.failure = f"Unexpected build-driver failure: {type(exc).__name__}: {exc}"
        builder.add_event("error", "driver_error", builder.failure)
    builder.write_report()
    sys.stdout.write(json.dumps(builder.base_report(), ensure_ascii=False, indent=2) + "\n")
    return 0 if builder.status in {"passed", "passed_with_warnings"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
