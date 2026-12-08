# Plagiarism and originality audit

**No similarity percentage can be stated.** No institutional or open-source similarity checker (Turnitin, iThenticate, DrillBit or similar) was available while the report was prepared. Before submission, the report must be run through the checker the department prescribes, and the result inserted in Appendix B.

## What was checked

1. **The revised report you supplied** (`Capstone_Project_Report_AI_Incident_Response_Engineer_revised.docx`), checked against these sources:
   - the reference report used for its format (`capstone_report.pdf`, a different project);
   - the team's literature-survey spreadsheet and IEEE survey paper draft;
   - the abstracts of the cited papers, as seen during reference checking.
2. **The new report**, written section by section from the project's own code, data and saved results.

The check was done by reading and comparing passages, not by an automated similarity tool.

## Findings in the revised report and what was done

| # | Location (revised report) | Concern | Source / cited? | Action in the final report |
|---|---|---|---|---|
| 1 | Front matter: certificate and declaration | Standard university wording, which every report shares | University template; no citation needed | Kept short and generic. Replace with the department's exact wording if one is prescribed. |
| 2 | Chapter 2, literature review paragraphs | Close to the team's own IEEE survey paper draft (same paper order, similar sentences). Reusing your own unpublished draft is not plagiarism, but checkers will flag it as a match if the draft has been submitted anywhere. | Team's own survey draft; not cited | Rewritten from scratch as one paragraph per paper, built from verified bibliographic details and the project's own perspective (relevance to each module). |
| 3 | Chapter 2, per-paper claims (e.g. "MicroRCA 89% precision", "Groot 952 incidents") | Facts taken from paper abstracts | Cited with [n] | Kept with citations. Numbers were checked against the abstracts during reference validation. |
| 4 | Gap table (G1–G6) | Same table as the team's survey paper | Team's own work | Kept as the team's own analysis, reworded. Claims limited to "among the reviewed papers". |
| 5 | Standard algorithm descriptions (Isolation Forest, PageRank, LSTM, MMR, Sentence-BERT, FAISS) | Textbook definitions resemble many sources | Cited [29]–[34] | Formulas kept, as standard notation. Explanations tied to this project's inputs, settings and limitations. |
| 6 | Comparison with commercial AIOps platforms (old Table 11) | Claims about products not measured or cited | Uncited | Removed. Only measured baselines are compared. |
| 7 | "No single published system …" (old 6.3) | Over-general claim | Unsupported | Limited to "among the reviewed papers". |
| 8 | Figures | All were project-made (diagrams drawn from the code; screenshots of the running app) | Own work | Kept or redrawn. New UML diagrams were drawn from the code. Captions give capture dates. |

No passage of the revised report was found to be copied from the reference report (`capstone_report.pdf`, a different project) or from the papers. The format reference supplied only structure.

## How originality was achieved

- Every technical statement was written from the repository: file names, function names, parameter values, dataset counts and recomputed results.
- Literature paragraphs state what each paper does in one or two sentences, then say why it matters to this project. That second part cannot come from the source paper.
- No synonym replacement or sentence shuffling was used to change existing text. Sections were written from scratch.

## Remaining risks for a similarity checker

- **Reference list and standard terms:** reference entries, algorithm names and formulas always match many documents. Most checkers can exclude the bibliography and quoted material.
- **Earlier team documents:** if the team's IEEE survey paper or earlier reports were uploaded to the same checker, Chapter 2 and the abstract may show matches with them. That is your own work, but tell the guide.
- **Certificate and declaration text** is common to all reports from the department.
