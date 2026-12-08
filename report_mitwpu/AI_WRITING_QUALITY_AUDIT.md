# Writing quality and authenticity review

This review looked for text that was generic, repetitive, exaggerated or not tied to the actual system, and rewrote it.

**On AI detection:** no AI-detection score is reported or promised. These detectors are unreliable and do not prove who wrote a text. The report was not altered to influence any detector: no deliberate errors, no artificial variation. The aim was clear, specific writing that the team can explain in the viva. Your university's rules on declaring AI assistance still apply.

## Problems found in the revised report and how they were fixed

| # | Pattern | Example from the revised report | Fix in the final report |
|---|---|---|---|
| 1 | Claims stronger than the evidence | "To our knowledge … no single published system runs …" | Limited to the 25 reviewed papers. Objectives restated with their measured results. |
| 2 | Unmeasured comparisons | Table comparing the system with "commercial AIOps platforms" | Removed. Only baselines run on the same 150 cases are compared. |
| 3 | Numbers whose meaning was wrong | "PageRank carries the largest weight (+9.82)", where the weight is in raw feature units | Replaced with the standardised weights, with an explanation of why the raw ones can't be compared |
| 4 | Results not reproduced | runbook hit@1 81.2%, 47 security tests, 190 tests | Recomputed or re-run: 81.1%, 49 tests, 192 on 1 Dec; the 2 Dec environment block stated |
| 5 | Results without their conditions | "every explanation passed the grounding check" | Qualified: the result applies to the template explainer only, since no LLM was used |
| 6 | Repeated summaries | The abstract, 6.1, 6.2 and 6.5 each restated the same numbers | Numbers appear once in Chapter 10; the conclusion maps them to the objectives without repeating the analysis |
| 7 | Generic area descriptions | General statements about AIOps and microservices | Each area in 1.2 names the module and algorithm that implements it |
| 8 | Vague dataset description | "736 cases … RE1 metrics only" | Archive structure, field names, record counts, missing values and the duplicate export described from the actual files |
| 9 | Placeholder-style author contributions | "[Contribution]" lists for every member | Part B written for Pranav Raikar's documented module; other members' rows left for them to write |
| 10 | Timeline with no evidence | none in the revised report | Milestone chart from file timestamps, trackers and Git history; start dates not invented |

## Style rules used

- Concrete facts: file and function names, settings, counts, dates.
- Each section says what was measured and under which conditions.
- Limitations sit next to the results they qualify, not only in one list at the end.
- A standard algorithm is explained by its role in this system, with a citation for the method itself.

## Sections the team should still personalise

- **Acknowledgement:** add one or two sentences about the guidance you actually received.
- **Part B:** read it against your own memory of the work. Change anything that does not match what you personally did, and add details only you know (problems you hit, decisions you made).
- **Outcome table:** the other members write their own objectives; the guide fills the learning outcomes.
