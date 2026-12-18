# Changes to the code after registration

The code registered on OSF is tag `registration-code`. Changes made after it:

1. **18 December 2026, data loading only.** `src/cloud_export.py` writes the analysis papers without paper IDs or author names (IDs become row numbers in random order, last authors become numbers), and `real_papers()` reads that copy when it exists, so the long runs can go to the cloud. The sensitivity analysis with reviews of confidence 3 or higher reads those scores from the same copy. No step of the analysis changed. On ICLR 2024-2025 with 20 bootstrap samples, every point estimate was the same as with the original data (largest difference 2e-16).

2. **18 December 2026, after an independent review of the registered code against the registration.** The review compared the code of tag `registration-code` with the registered text, line by line, without seeing any result. Its report is kept with the project files. The outputs of the registered code are kept unchanged in `results/registered_code/`; the outputs in `results/` are from the corrected code. Both are reported in the paper.

   Changes that bring the code in line with the registered text:

   1. **Group labels and the decision (section 4).** The registration says that the label must not depend on the decision on the paper itself. The registered code compared every DBLP person with the author's name, from a DBLP dump made after the decisions. An accepted paper creates a DBLP page for an author who had none, so a new author of an accepted paper with a common name had a page of their own with no earlier paper among the candidates, while the same author of a rejected paper did not. Now only DBLP persons with a record dated before the year of the ICLR edition are candidates (`src/dblp_first_year.py`, `src/paper_groups.py`); a profile link to a page without such a record is treated as no link. Of the decided papers with at least 4 scores in 2021-2025, 17 move from unknown to experienced and 2 from first-time to unknown, and no paper leaves the experienced group (1,634 first-time and 16,572 experienced, against 1,636 and 16,555; full tables per period in `results/review_checks/label_transitions.csv`; an earlier version of this note gave 41 and 6, which was wrong). The price of the new rule: a truly new author who shares a name with an older DBLP person with such a paper is now labelled experienced or unknown for accepted and rejected papers alike; how often this happens depends on how common names are, which differs between countries. The labels of the registered code are kept as a sensitivity analysis, together with labels that ignore the DBLP pages named on profiles, since an author may add such a link after an acceptance.
   2. **Bootstrap of H3 (section 5.6).** The registered code drew papers from all years together; it now draws them within each year, as registered.
   3. **Noise-only gap (section 5.5).** The registered code refitted the score model on decided papers only and computed the gap once, without controls, on all decided papers. It now uses the score model of section 5.2 (all papers with scores, withdrawn papers included) and the same papers and controls as each H3 result it is printed next to, also in the sensitivity analyses, as registered.
   4. **Pooled numbers (section 5.1).** The run that gives H2 (2017-2025) also wrote a gap and its parts pooled over 2017-2025. It now keeps only the spread ratio.
   5. **Check of the score model (section 5.2).** The comparison of the score model with split-half in 2021-2025 was not computed. It is now, against both split-half versions; the rule-per-group version decides whether 2017-2020 is exploratory.
   6. **Losses (section 3).** Papers withdrawn after the decision were counted as withdrawn and as decided. They are now counted apart. The groups "unknown" and "authors_hidden" are the papers lost because an author's history is not known.
   7. **Sensitivity analyses (section 6).** Withdrawn papers counted as rejected in H3, and H3 within prestige groups, now keep the other controls of the main H3. The analyses of papers with exactly 4 and with 5 or more reviews keep the decision rule fitted to all decided papers. The rule with prestige keeps papers of unknown prestige as a level of its own. Papers with hidden authors are left out when unknown papers are assigned to each group. The other definitions of experience are also run with one rule for both groups, which H1 needs.
   8. **First run (section 5.7).** The registered code also ran 2026 and the losses of all years in the first run. It now runs 2024-2025 only. This is a deviation of its own: section 5.7 asked for the first run on 2024-2025 before the main analysis, and it was not done that way; the first run with real labels ran at the same time as the main analysis (see the timeline below). Its result is reported as a 2024-2025 subset, not as a separate stage.
   9. **Registration guard (section 10).** The registered guard only checked that the file `docs/osf-registration.txt` existed; it now also checks that this file holds the OSF address. The file was written with the address before the first run with real labels (timeline below), so the weaker guard did not let any run through early.

   Additions, labelled as such:

   - H3 on papers with at least 4 scores, the set that the H3 counts of section 5.5 describe. The main H3 stays on all decided papers, as in the registered code, since the text does not name the set.
   - The one-sided p-value of H3, next to the registered two-sided one with its sign check. It was added after the results were seen, changes no decision and is not used in the paper.
   - A column `planned` in the sensitivity results: registered, added after the code review, or exploratory (not in section 6: H3 with prestige, preprint or area as the only control).
   - The arXiv match rate per year (`results/arxiv_match_rate.csv`) and the share of authorships linked by each route (`results/link_shares.csv`).

   Points checked without a change:

   - Workshop invitations of 2017 and 2018 have the status "rejected" in the data, so they count as rejected everywhere, as registered.
   - The DBLP papers are restricted to the main tracks of ICLR, NeurIPS and ICML when the DBLP file is built (`src/dblp_dataset.py`, before registration).
   - The 80% rule of section 3 counted links through the title of an accepted paper, which the labels do not use. A first count without them (79% to 84% in 2021-2026, 45% to 54% in 2017-2020, in `results/link_shares.csv`) only counted authorships whose stored link came from another route, so it left out every authorship linked by title. Recounted on 18 December 2026 after the review of the results, with every authorship sent through the routes the labels use (name, profile names, DBLP page on the profile): at least one DBLP person is found for 95% to 99% of authorships in every year 2017-2026, and one with a record dated before the ICLR year for 88% to 97% (`results/review_checks/link_shares_label_routes.csv`). The 80% rule holds in every period on the routes the labels use. A name match is not a confirmed identity; how often the label is wrong is measured separately (`results/group_label_check.csv`).
   - The false-alarm rate in section 7 was computed for the rule-per-group interval alone. H1 needs both intervals, so its false-alarm rate is at most that.
   - There is no code for 2027 yet. It will be added when ICLR 2027 decisions and authors are public, and listed here.

   **Effect on the results** (cloud run of 18 December 2026, 2,000 bootstrap samples; registered code in brackets). Split-half gap 2021-2025: -12.3 points, 95% interval -14.2 to -10.7 (-12.3, -14.1 to -10.5); with one rule for both groups -12.3 (-12.2). Score model against split-half: 0.5 points apart, so 2017-2020 is not exploratory. H2: log spread ratio 0.038, p = 0.0003 (0.038, p = 0.0004). H3 with controls: -1.16 points, -2.15 to -0.21 (-1.19, -2.14 to -0.20); noise-only gap of the same papers -6.2 (-6.0); p = 0.021 (0.018). On papers with at least 4 scores: -1.12, -2.26 to +0.01. The tests give the same answers: H1 supported, not similar, H2 supported, H3 not supported. All 30 registered sensitivity analyses of the gap keep the sign of the main result, and the added ones too; the largest change is the rule with prestige, -12.5 (-12.1). Losses: in 2025, 32% of first-time and 23% of experienced submissions were withdrawn before the decision (the registered count, which also held withdrawals after the decision and used the registered labels, gave 36% and 24%).

3. **18 December 2026, after an independent review of the results and their reading.** The review saw the registration (without the author line), all result tables and this list, not the code. Its report is kept with the project files. It found every registered verdict consistent with the numbers. Nothing registered was changed; the checks it asked for were added in `src/review_checks.py`, all exploratory or descriptive, outputs in `results/review_checks/`:

   - Acceptance rate, mean score and distance to each year's acceptance line, by year and group, for decided, withdrawn and desk-rejected papers (`describe.csv`, `distance_shares.csv`).
   - Flip probability by distance to each year's line, with tails merged so that every paper appears (`flip_by_distance.csv`), and the split of the mean flip probability into 2a(1-a) - 2Var(p) plus a remainder, with experienced papers reweighted to the distances of first-time papers (`ceiling.csv`).
   - Score values used each year (`scales.csv`) and reviewer SD at the same mean score, by year (`spread_same_scores.csv`).
   - The label transitions of item 2.1 (`label_transitions.csv`), arXiv match by decision and group (`preprints_by_decision.csv`), losses with every submission in exactly one column (`losses_reconciled.csv`), and the recount of the 80% rule (`link_shares_label_routes.csv`).
   - The published prestige numbers of Ibrahim, Rahwan and Zaki (2026) with their stated rules and nine top-25 lists from CSRankings (other year windows, AI areas only, US only), and their gap at the same scores (`ibrahim_lists.csv`, `ibrahim_same_scores.csv`, `ibrahim_list_members.csv`).
   - In the cloud: the noise-only reference of H3 when the decision step knows the scores plus 0, 1, 2 or 4 more reviews or the true quality, with its spread over 200 redraws (`noise_only_by_knowledge.csv`); H3 with a flexible score function, with unknown prestige kept as a level, without controls on the papers of the main result, and by preprint before review (`acceptance_versions.csv`); the score model on the papers of the split-half estimate only (`model_check_same_papers.csv`).

   Not done: a common vocabulary for the primary areas of 2023 and 2024-2025 (the two lists do not map one to one; the H4 rows are shown with their year range instead).

## Timeline (all times UTC)

| When | What |
| --- | --- |
| 2026-12-17 06:42 | Code tagged `registration-code` (commit ae4181b) |
| 2026-12-17 07:10 | Registration posted on OSF (https://osf.io/g2jws, DOI 10.17605/OSF.IO/G2JWS); approved 2026-12-18 |
| 2026-12-18 04:26 | OSF address written to `docs/osf-registration.txt` (commit ff5bf41) |
| 2026-12-18 04:29 | First run with real labels started in the cloud: first run, main analysis and sensitivity analyses together (commit c2c61f4) |
| 2026-12-18 04:41 | Outputs of the registered code saved (commit e1652a0) and read by the analyst |
| 2026-12-18, after 04:41 | Independent review of the registered code against the registration; it saw the code and the registration, not the outputs |
| 2026-12-18 06:02 | Corrections committed (commit d66e751); they were chosen after the outputs of the registered code had been seen |
| 2026-12-18 06:28 | Outputs of the corrected code saved (commit 0c44ffb) |
| 2026-12-18 | Independent review of the results and their reading (item 3) |

Before 2026-12-17 07:10 no statistic that splits scores or decisions by author group was computed; the tests before then used random labels or made-up data.
