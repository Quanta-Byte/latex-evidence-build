# Evidence, result, and exception rules

This reference defines minimum records, not a replacement for a case's `output_contract`. If the contract uses different field names or requires a different shape, follow the contract and retain these facts in the appropriate contracted fields or auxiliary JSON files.

## Source map

Create the map while drafting. One entry should contain:

```json
{
  "output": "main.tex:42",
  "kind": "claim|number|equation|table|figure|citation|term",
  "content": "Short identification of the statement or object",
  "source": "supplied_materials/paper.pdf",
  "locator": "p. 4, Eq. (3)",
  "evidence_type": "supplied|external|template|inference",
  "note": "Optional condition, qualifier, or adaptation"
}
```

Use a page/section/table/equation locator only after seeing it in that source. For a text file, use a line or named section; for external material, use a retrieved DOI or URL. Template metadata is not scientific evidence. Mark an inference explicitly and explain its basis. Never reconstruct plausible page numbers or bibliographic data from memory.

For a revision, retain the original claim's strength and conditions. A source conflict should identify both locators and the unresolved difference; do not silently choose the convenient value.

## Change record

A useful record is specific and limited to an actual change:

```json
{
  "location": "main.tex:56",
  "action": "Replaced the undefined reference with \\eqref{eq:rate}",
  "reason": "The equation label exists and matches the intended rate equation",
  "source": "supplied_materials/paper.pdf, p. 4, Eq. (3)"
}
```

For new text, use `action` and `after`; for deletion, record `before` and `reason`; for build-only fixes, use `source: "build-report.json, event ..."`. Do not record generic entries such as `edited text` or `fixed errors`.

## Result status

- **success**: all contracted artifacts and editable dependencies exist at their required paths; the final source revision built successfully; no missing inputs, duplicate labels, unresolved references/citations, or required placeholders remain; required evidence and changes are traceable; required semantic and visual checks passed.
- **partial**: a usable source/PDF or other contracted artifact exists, but compilation, references, contract coverage, evidence, or verification is incomplete. Name the unfinished stage and each affected artifact.
- **failed**: the principal contracted artifact could not be produced. Still emit `result.json`, any honest diagnostic artifacts, and the underlying reason.

An unavailable optional renderer does not change a build's exit code, but it makes visual verification unverified and prevents `success` when visual inspection is required. Overfull-box or cosmetic warnings require review, not automatic failure. A final nonzero compiler exit, missing PDF, unresolved citation/reference, or required missing artifact prevents `success`.

## Minimal structured result pattern

The following is an **illustrative pattern only**. Add every original `output_contract` field verbatim and do not assume these illustrative names override it.

```json
{
  "case_id": "copied-exactly-from-case-json",
  "status": "partial",
  "artifacts": [
    {"path": "manuscript/main.tex", "role": "editable_source"},
    {"path": "build/main.pdf", "role": "compiled_preview"}
  ],
  "sources": [],
  "changes": [],
  "uncertainties": [
    {"kind": "visual_verification", "detail": "Renderer unavailable; PDF pages not inspected"}
  ],
  "verification": {
    "source_audit": "source-audit.json",
    "build_report": "build-report.json",
    "semantic_check": "passed|partial|not_performed",
    "visual_check": "passed|partial|not_performed"
  }
}
```

Do not list nonexistent artifacts or use `passed` for an unexecuted check. If `case_id` cannot be recovered, use a clear null/unknown value permitted by the contract and identify that failure rather than fabricating an identifier.

## Failure handling

| Condition | Required action |
|---|---|
| Missing or ambiguous main file | Inspect candidates; choose only from evidence or mark ambiguity. Do not silently merge projects. |
| Missing class, package, font, image, or bibliography | Record exact name, dependent file, and build/audit event. Use only compatible supplied resources. |
| Conflicting facts or parameters | Preserve both values and locators; request/mark confirmation instead of guessing. |
| Unreadable PDF text | Render the relevant pages or use OCR; mark any remaining unreadable content. |
| Compiler unavailable or timeout | Emit the build report and partial/failed result with the attempted command or unavailable tool. |
| Repeated root error | Stop repeating the same strategy; reassess the actual log and narrow the fix. |
| Late source edit | Rerun both audit and build so reports describe the delivered revision. |
| Output path outside the portable project | Copy required dependencies into the contracted artifact set and repair relative references before final build. |
