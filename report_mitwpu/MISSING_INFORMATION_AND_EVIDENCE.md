# Missing information and evidence

These items could not be filled or confirmed from the files available. Each one appears in the report as a placeholder in square brackets, or is stated as a limitation.

## Administrative details (needed before submission)

| Item | Where in the report | Status |
|---|---|---|
| PRN of all four students | Title page, certificate, declaration, Part B, outcome table | Missing. Only Pranav Raikar's roll number (41) was supplied. |
| Semester and class | Certificate, Part B | You supplied "TY CSE, sixth semester". This should be checked against the 2026–27 academic records. |
| Project coordinator and head of school / program director names | Certificate | Missing |
| Fourth member Vaansh Asija: module, objectives, PRN | Title page, Table 3, Table 11, outcome table | He appears only in the revised report; no module is recorded in the project documents |
| Krishna Singh's and Mansi Bagal's objective statements | Outcome table | Each student should write their own |
| Learning outcomes column | Outcome table | Filled by the guide |
| Acknowledgement sentence | Acknowledgement | Personal; to be written by the students |
| Dates and signatures | Certificate, declaration | Left blank on purpose |

## Academic evidence

| Item | Status |
|---|---|
| Similarity (plagiarism) report | Not available. Run the department's checker and insert the result in Appendix B. |
| Base paper(s) | No base paper is named in the project documents. Appendix A proposes RCAEval [26] and BARO [27]; confirm with the guide. |
| Publication status | No submission or acceptance is recorded. Survey-paper drafts exist (October 2026). |
| References [6], [9], [13], [15], [18], [19] | Partly or not verified. See REFERENCES_VALIDATION.md. |

## Technical evidence

| Item | Status |
|---|---|
| Full test suite on 2 Dec 2026 | 160 passed. 32 failed or errored because Windows Smart App Control blocked `sklearn ... _gradient_boosting` and `torch_python.dll`. The last full pass (192/192) was on 1 Dec 2026. Fixing this needs a change to the Python environment, which was not made without your approval. |
| Per-case detection outputs | Not stored; only aggregate detection metrics exist, so detection numbers could not be recomputed independently. |
| Live-mode processing times (209 / 796 ms) | Taken from the evaluation report; not re-measured. |
| LLM explanations | Not tested: no API key on the development machine. |
| MySQL / docker-compose deployment | Not tested: Docker is not installed. |
| Live cluster (Prometheus, Loki, Jaeger) | Not implemented (stub only). |
| Dataset validation script (16 checks) | Documented in PROJECT.md; not re-run on 2 Dec 2026. |
| Screenshots of the incident pages | Taken 27 Nov 2026, before the 1 Dec change-password link was added to the sidebar. They still match the incident pages. |
| Duplicate RE2-OB export | One case folder duplicates another experiment. All published results include it; the effect on the results was not measured separately. |

## Activity start dates

The project plan uses milestone dates only. Start dates of activities were never recorded, so no Gantt bars were drawn.
