---
name: latex-evidence-build
description: "Use for scientific LaTeX manuscript writing, template migration, equation/table/citation revision, compile-error diagnosis, and reproducible PDF delivery when facts must remain traceable to supplied papers or notes. Especially useful for Harbor cases with /input/case.json, task.md, a TeX template, and /app/output/result.json. Do not trigger for non-LaTeX office documents, general paper summarization without a TeX deliverable, or numerical reproduction of paper figures."
---

# Evidence-preserving LaTeX writing and build repair

Produce editable scientific LaTeX that satisfies the case contract, preserves the source material's claims and qualifiers, and builds reproducibly. Treat compilation and semantic fidelity as separate checks: a PDF never proves that the science is correct.

## Operating contract

1. Read the actual `/input/case.json`, the supplied `task.md`, `environment/resources.yaml` when present, and the real source materials. The case may place `task.md` beside `case.json` or in the initial working directory; locate it without assuming an unprovided file exists.
2. Copy the exact `case_id`. Treat the case's `output_contract` as authoritative for required fields, filenames, formats, and destinations. Preserve every contracted field; add evidence fields without renaming or replacing contracted ones.
3. Treat `/input` as read-only. Work in `/app/work`, and put final source, all local dependencies, build products, previews when requested, logs, and `result.json` under `/app/output` or the exact paths required by the contract.
4. Save an honest partial `result.json` as soon as the contract is understood, then update it after each material improvement. On a handled failure, still write the best available result with the failed stage and concrete limitation.
5. Use the installed Skill's absolute resource paths. In the evaluator these are `/skills/weekly-skill/scripts/latex_audit.py` and `/skills/weekly-skill/scripts/latex_build.py`; elsewhere resolve them from the loaded Skill directory, never from the process working directory.

## 1. Establish requirements and evidence before editing

- Extract the requested audience, language, section structure, template, engine, bibliography style, page/word limits, required equations/tables, and output filenames.
- Inventory `.tex`, `.cls`, `.sty`, `.bst`, `.bib`, image, font, PDF, and data files. Select the main file named by the task; otherwise prefer a root `.tex` containing `\documentclass`. Do not guess among multiple plausible main files: inspect them and record the choice or uncertainty.
- Read the source paper or notes before drafting. Use supplied parsed text when available; otherwise use the provided PDF text tool. Render pages when equations, tables, or figures cannot be recovered reliably from text.
- Maintain a source map while writing, not afterward. Every consequential claim, number, equation, table value, adapted caption, and citation needs an output locator and a source locator. Do not invent page numbers, DOIs, values, or bibliography metadata.
- Preserve established results, preliminary findings, negative results, conditions, units, uncertainty, and qualifications at the strength stated in the material. Missing, conflicting, unreadable, and inferred inputs are different conditions; record them separately.

See `references/evidence-and-result.md` for the minimum evidence and result records.

## 2. Prepare a portable project and audit it

Copy the relevant template and source project into `/app/work`, preserving relative paths. Keep the delivered `.tex` editable and its includes, graphics, class/style files, bibliography, and fonts together as required. Do not leave links to scratch files or author-specific absolute paths.

Run the deterministic audit before the first build:

```bash
python3 /skills/weekly-skill/scripts/latex_audit.py \
  --root /app/work/project \
  --main main.tex \
  --out /app/output/source-audit.json
```

The audit checks braced `\input`/`\include`, graphics and local bibliography paths, labels/references, citation keys against supplied `.bib`/`.bbl` files, duplicate labels, and obvious placeholders. It does **not** verify scientific meaning, macro-expanded paths, or every LaTeX construct. Treat its errors as blocking findings and its warnings as review items, not as proof of correctness.

## 3. Make minimal, traceable edits

- Follow the requested template rather than replacing it with a familiar one. Preserve required class options, metadata fields, theorem environments, bibliography configuration, and section ordering.
- Fix the root cause at the location identified by the log. Avoid hiding problems with `\hbadness` changes, arbitrary negative spacing, `\resizebox` on wide tables, suppressed warnings, draft mode, or removal of required content.
- Use semantic labels and `\ref`/`\eqref`/`\cite`; do not manually duplicate equation, figure, table, or reference numbers. Preserve notation and units consistently across prose, equations, tables, and captions.
- Do not add packages or fonts unless needed and available. Respect package ordering and engine requirements. Do not auto-install system packages, TeX packages, or fonts during a scored run.
- Record each scientific or structural change with its location, action or before/after text, reason, and supporting source. Record template and build fixes as well.

## 4. Build once with a bounded strategy

Select the engine from the task/template first. Otherwise let the script choose an installed tool: `latexmk`, then `tectonic`, then an inferred direct engine. XeLaTeX is inferred for `ctex`, `fontspec`, `unicode-math`, or `xeCJK`; LuaLaTeX for Lua-specific packages; pdfLaTeX otherwise. Override when the template requires another engine.

```bash
python3 /skills/weekly-skill/scripts/latex_build.py \
  --root /app/work/project \
  --main main.tex \
  --out-dir /app/output/build \
  --report /app/output/build-report.json \
  --engine auto \
  --max-passes 4 \
  --timeout 120
```

For a known engine, replace `auto` with `latexmk`, `tectonic`, `pdflatex`, `xelatex`, or `lualatex`. With `latexmk`, `--tex-engine xelatex` or `--tex-engine lualatex` selects the underlying engine.

The script selects one available strategy and never switches engines after a source error. It runs noninteractively without shell escape, uses bounded passes, detects Biber/BibTeX metadata for direct builds, records argument vectors and exit codes, and writes a JSON report even on tool failure or timeout. A report is a record of execution, not independent scientific validation.

When compilation fails:

1. Read the structured events and the original `.log` around the first root error. Use file/line information to distinguish it from later cascade errors.
2. Repair one defensible root cause, add the change record, and rebuild. Do not retry the same edit repeatedly.
3. For a missing class/package/font, identify the exact dependency and affected file. Use a supplied alternative only when compatible with the task; otherwise leave a partial result and name the missing resource.
4. For permission, timeout, malformed input, or unavailable renderer/compiler failures, report the actual state. Never claim compilation from source inspection alone.

## 5. Verify content and presentation independently

After the final build:

- Require the contracted editable `.tex`, its portable dependencies, and the expected nonempty PDF. Copy the main source and build products to their contracted output paths without breaking relative references.
- Rerun `latex_audit.py` on the exact delivered source project. Resolve missing files, duplicate labels, undefined references/citations, and required placeholders. Cosmetic warnings alone do not invalidate a build, but inspect relevant overfull boxes and layout warnings.
- Render the actual final PDF with the provided renderer and inspect representative pages, especially title/metadata, equations, wide tables, figures, bibliography, and the last page. Check clipping, blank content, overlapping text, unresolved `??`, and required sections. If rendering is unavailable, mark visual inspection unverified.
- Compare required statements, numbers, symbols, units, table values, captions, citations, and conclusions against the source map and original materials. This human/agent semantic check is mandatory; neither script performs it.
- Confirm that `build-report.json` describes the final source revision. If source changed after the last build, rebuild.

## 6. Finalize `result.json`

Use the exact `case_id` and all original `output_contract` fields. Include or reference:

- `status`: `success`, `partial`, or `failed` according to the rules in the reference;
- contracted artifacts with real relative paths and file roles;
- source/evidence mappings with output and source locators;
- concrete change records;
- uncertainties, missing inputs, conflicts, assumptions, and manual-confirmation items;
- audit/build reports, engine/version/commands, and visual/semantic verification status.

Use `success` only when every contracted artifact exists, the delivered source passes its final build, no unresolved blocking audit finding remains, required source mappings and change records are present, and required content/visual checks passed. Use `partial` when usable artifacts exist but any contracted item or verification remains incomplete; use `failed` when the principal requested artifact cannot be produced. A PDF with unresolved citations/references is partial.

Keep the final response concise: state the delivered paths, actual build outcome, unresolved limitations, and where to inspect evidence. Do not invent scores, official-case results, or environment capabilities.
