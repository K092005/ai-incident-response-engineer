# References validation

Checked on 2 December 2026 with web searches against publisher pages, DBLP, Crossref, arXiv and university repositories. "Verified" means the authors, title, venue and year were confirmed in at least one bibliographic record. A DOI is given only when a record showed it. Nothing was invented. Where a detail could not be confirmed, the reference list in the report says so in square brackets.

## Summary

| Result | Count | References |
|---|---|---|
| Verified (some details added) | 21 | [1]–[5], [7], [10]–[12], [14], [16], [17], [20]–[22], [24]–[29] |
| Corrected | 2 | [8] venue, [23] title |
| Partially verified (venue or year not confirmed) | 5 | [6], [9], [13], [15], [18] |
| Not verified | 1 | [19] |
| Standard references, not re-checked online in this session | 5 | [30]–[34] |

[18] has only an indirect trace (a citation in a later paper), so it is counted under "partially verified" in the report and "not verified" in the spreadsheet.

## Corrections made to the earlier report

| Ref. | Earlier report | Corrected to | Source |
|---|---|---|---|
| [8] OutSpot | "IEEE Trans. Commun., 2023" | IEEE Transactions on **Computers**, 2023, doi 10.1109/TC.2023.3272288 | AMiner and Bohrium records |
| [23] Jin et al. | "Breaking the cycle of recurring failures: Generative AI and root cause analysis…" | "…: **Applying** Generative AI **to** Root Cause Analysis in Legacy Banking Systems", AIOps workshop at ICSE 2025, arXiv:2411.13017 | arXiv |
| [4] MicroDiag | "IEEE/ACM, 2021" with no venue | CloudIntelligence workshop (ICSE 2021), pp. 31–36; authors completed | ICSE 2021 / researchr program |
| [12] HRCA | no authors | E. Yu et al. (Huawei), ISSREW 2023, pp. 63–68 | IEEE CSDL / IEEE Xplore |
| [20] LogExpert | no authors | J. Wang, G. Chu, J. Wang, H. Sun, Q. Qi, Y. Wang, J. Qi, J. Liao; doi 10.1145/3639476.3639773 | ICSE 2024 program, Crossref |
| [26] RCAEval | "L. Pham et al." | full author list and doi 10.1145/3701716.3715290 | arXiv 2412.17015 |
| Survey sheet, HRCA | "supervised random walk" | not confirmed by the abstract, so the report no longer relies on it | IEEE Xplore abstract |

## Items to check before submission

1. **[6] PatternMatcher:** the ISSRE 2021 venue comes from the team's survey. The paper itself (Wu, Zhao, Pei et al.) was found but not its venue. Check DBLP or IEEE Xplore.
2. **[9] RobustSpot:** IEEE TSC is confirmed, but the year is listed as 2022 in one record and 2023 in another.
3. **[13] DiagFusion:** arXiv:2302.10512 is confirmed. Check the TSC volume and pages.
4. **[15] AlertRCA:** the paper is confirmed; the CCGrid 2024 venue is not.
5. **[18] Han et al.:** not found in any index; only a citation in a later paper. If it cannot be confirmed, replace it or remove it.
6. **[19] Self-supervised spatio-temporal detection (WCCCT 2025):** the title appears on an aggregator only, with no authors or venue. Replace it or remove it if it cannot be confirmed.
7. **[1] CloudRanger:** the DOI comes from Scinapse; confirm it on IEEE Xplore.

## Citation consistency

- All 34 references are cited in the text. In-text numbers follow the reference list (IEEE numeric style).
- The base papers in Appendix A are [26] (RCAEval) and [27] (BARO). The project documents do not name an official base paper, so confirm this with the guide.

## Sources opened

- [CloudRanger (Scinapse)](https://www.scinapse.io/papers/2821372324)
- [MicroRCA (HAL)](https://hal.archives-ouvertes.fr/hal-02441640)
- [MicroCause (Lancaster)](https://eprints.lancs.ac.uk/id/eprint/161159)
- [MicroDiag (CloudIntelligence 2021)](https://conf.researchr.org/details/cloudintelligence-2021/cloudintelligence-2021-papers/4/MicroDiag-Fine-grained-Performance-Diagnosis-for-Microservice-Systems)
- [Groot (arXiv)](https://arxiv.org/abs/2108.00344v2)
- [PatternMatcher (Bohrium)](https://bohrium.dp.tech/paper/arxiv/621635bd91e011b46d7ce50a)
- [PinSQL (ICDE 2022)](https://computer.org/csdl/proceedings-article/icde/2022/088300c549/1FwBAP5RLHi)
- [OutSpot (AMiner)](https://www.aminer.org/pub/64fb99903fda6d7f063e3797/efficient-and-robust-kpi-outlier-detection-for-large-scale-datacenters)
- [Raeiszadeh et al. (Lund)](https://lup.lub.lu.se/search/publication/1f629ae5-15c8-46b3-aa34-9ac31d7d407c)
- [DyAlert (DBLP)](https://dblp.uni-trier.de/rec/conf/kbse/ChenZDYPOYWQL23.html)
- [HRCA (IEEE Xplore)](https://ieeexplore.ieee.org/document/10301314/)
- [DiagFusion (arXiv)](https://arxiv.org/abs/2302.10512v2)
- [UAC-AD (DBLP)](https://dblp.uni-trier.de/rec/journals/tsc/LiuHJJHWL24.html)
- [AlertRCA (Bohrium)](https://bohrium.dp.tech/paper/arxiv/6705be9401d2a3fbfc259079)
- [MicroNet (Crossref)](https://api.crossref.org/works/10.1109%2FTNSM.2024.3387552)
- [Dynamic alert suppression (ICSE-SEIP 2024)](https://conf.researchr.org/details/icse-2024/icse-2024-software-engineering-in-practice/41/Dynamic-Alert-Suppression-Policy-for-Noise-Reduction-in-AIOps)
- [LogExpert (ICSE-NIER 2024)](https://conf.researchr.org/details/icse-2024/icse-2024-new-ideas-and-emerging-results/16/LogExpert-Log-based-Recommended-Resolutions-Generation-using-Large-Language-Model)
- [LLM-ID (arXiv)](https://arxiv.org/abs/2506.17900v1)
- [COCA (arXiv)](https://arxiv.org/abs/2503.23051)
- [Jin et al. (arXiv)](https://arxiv.org/abs/2411.13017v1)
- [InstantOps (SPEC)](https://research.spec.org/icpe_proceedings/2024/proceedings/p119.pdf)
- [ServiceAnomaly (Polytechnique Montréal)](https://publications.polymtl.ca/57224/)
- [RCAEval (arXiv)](https://arxiv.org/abs/2412.17015)
- [BARO (arXiv)](https://arxiv.org/pdf/2405.09330)
- [Drain (author page)](https://pinjiahe.github.io/publication/2017-ICWS)
- [Isolation Forest (researchr)](https://researchr.org/publication/LiuTZ08)
- [Holistic RCA citation trace (TAMO, arXiv)](https://arxiv.org/html/2504.20462v4)
- [Spatio-temporal paper (aggregator)](https://boch.sciencegate.app/works/W4411271422)
