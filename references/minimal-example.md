# Minimal calling example

This is a **synthetic usage example**, not an official case or a claim that a compiler was run.

## Example input

Assume `/app/work/project/main.tex` contains:

```latex
\documentclass{article}
\begin{document}
The measured rate was $2.5\,\mathrm{s}^{-1}$~\cite{demo2024}.
\bibliographystyle{plain}
\bibliography{references}
\end{document}
```

and `/app/work/project/references.bib` contains a real `demo2024` entry. The case's factual notes must explicitly support the value `2.5 s^-1`; the citation alone is not enough. An example source-map entry would locate that value in the supplied notes and the BibTeX metadata in the supplied `.bib` file.

## Calls

```bash
python3 /skills/weekly-skill/scripts/latex_audit.py \
  --root /app/work/project --main main.tex \
  --out /app/output/source-audit.json

python3 /skills/weekly-skill/scripts/latex_build.py \
  --root /app/work/project --main main.tex \
  --out-dir /app/output/build \
  --report /app/output/build-report.json \
  --engine auto --max-passes 4 --timeout 120
```

On a machine where the Skill is installed elsewhere, replace `/skills/weekly-skill` with that loaded Skill directory. The scripts require Python 3.9+ and use only the standard library. Building requires an existing compatible TeX tool; auditing does not.

## Illustrative audit output

```json
{
  "status": "passed",
  "main": "main.tex",
  "counts": {"source_files": 1, "labels": 0, "references": 0, "citations": 1},
  "issues": []
}
```

## Illustrative build output

```json
{
  "status": "passed_with_warnings",
  "engine": "latexmk",
  "pdf": "build/main.pdf",
  "events": [
    {"severity": "warning", "code": "overfull_box", "message": "Overfull \\hbox ..."}
  ]
}
```

This example status would require inspecting the affected line before final delivery. If no TeX engine is installed, the real script instead emits `status: failed` with a `tool_unavailable` event and a nonzero exit code; it does not create a fictitious PDF.
