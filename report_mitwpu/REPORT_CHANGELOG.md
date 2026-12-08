# Report changelog

- **Original (preserved, not modified):** `C:\Users\Pranav\Downloads\Capstone_Project_Report_AI_Incident_Response_Engineer_revised.docx`
- **New:** `FINAL_MITWPU_BTECH_PROJECT_REPORT.docx` and `.pdf` (92 PDF pages, 29 figures, 25 tables, 34 references)
- **Date:** 2 December 2026

## Structure

- **New structure:** the report now follows the MIT-WPU BTech format for semester 2026–27.
  - PART A has sections 1–10, then Applications, Conclusion, References, Publication Details and Appendices A–B, plus C and D.
  - PART B (individual contribution) follows, with the exact format headings and the Project to Outcome Mapping table.
- **Old structure:** the earlier six-chapter structure (taken from another department's report) was replaced.
- **New sections required by the format:**
  - Project Requirements: resources, reusable components, requirements rationale, risk table, functional specifications, interfaces, sustainability, quality management, security;
  - System Analysis: design considerations, assumptions, constraints, modules, low-level design, UML;
  - Project Plan;
  - Performance Evaluation and Testing: complexity analysis, test types, a 20-case test plan, testing screenshots, adverse environmental impacts;
  - Deployment Strategies and Security Aspects;
  - Applications; Publication Details.
- **Part C formatting:**
  - Times New Roman; body 12 pt; sub-headings 14 pt bold; 1.5 line spacing with 0 pt before and after; justified text.
  - No page numbers on the title and certificate pages; roman numerals from the Abstract to the contents lists; arabic numbering from 1 at Part A; all page numbers centred.
  - Letter page size with 1-inch margins, taken from the format file.
  - Official MIT-WPU logo taken from the format file.
- **Front matter:**
  - The certificate is for Pranav Raikar only (individual copy); the earlier version had four certificates.
  - "Department of Computer Engineering and Technology" was changed to "School of Computer Engineering and Technology", as in the format file.

## Technical corrections (verified against code and data)

| Change | Reason |
|---|---|
| Ranker weights now standardised (PageRank +2.17, temporal +0.81, coverage +0.73, victim −0.46, severity rank −0.65) | The earlier values (+9.817 etc.) were raw-unit coefficients that cannot be compared across features |
| Runbook hit@1: 81.2% → 81.1% (99 of 122) | Recomputed from agent_test_cases.csv |
| MRR: BARO-style 0.904 → 0.905; N-sigma end to end 0.787 → 0.788 | Recomputed from rca_test_ranks.csv |
| Security tests: 47 → 49; system tests: 190 → 192 | Re-run results |
| Correlation rule now includes "services missing from the graph are joined on time alone" | grouping.correlate() |
| RCA status names and thresholds (0.25, 0.10) added | rca/engine.py |
| Isolation Forest and LSTM per-application persistence and quantiles added | detection_params.json |
| LSTM autoencoder architecture described exactly | learned.py |
| Dataset: 736 folders = 735 experiments + 1 duplicate export | Inventory and the RCAEval paper |
| Dataset: record counts, field names, missing values, archive structure | Profiled from the combined files |
| Labels: fault_end_time and affected_services are empty and unused | combined_labels.csv |
| Hardware stated: Intel Core 5 210H, 16 GB RAM | System query |
| Commercial-platform comparison removed | Not measured |
| "Runbook first when RCA correct 85.5%" removed | Not recomputed |
| OutSpot venue corrected to IEEE Transactions on Computers | Publisher record |
| Jin et al. title corrected | arXiv |
| Authors added for [4], [12], [20]; DOIs added where found | Reference validation |
| Literature review now discusses all 25 papers individually, plus an 8-column comparison table | Format and prompt requirement |

## New figures (drawn from the code or captured from the running app)

- Diagrams: end-to-end methodology; component architecture; DFD levels 0–1; use case; activity; sequence; ER (from models.py); deployment; RCA module design; milestone timeline.
- Testing screenshots (2 Dec 2026): security tests (49 passed), pipeline tests (27 passed), dashboard lint and build.
- App screenshots (2 Dec 2026): the "Forgot password?" dialog, the change-password dialog, the projects list and the RE2-OB datasets page.
- Kept from 27 Nov 2026: incident pages, RCA, graph, AI investigation, project RCA and the report page.

## Removed

- **Individual-contribution placeholders for all members (old 6.7):** replaced by Part B for Pranav Raikar plus the outcome table.
- **Old "Novelty", "Comparison with existing methods" and "Key achievements" sections:** merged into Chapter 2 (gaps), Chapter 10 (analysis) and Chapter 12 (accomplishments), so the same numbers are not repeated.
