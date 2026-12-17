# Pre-registration: decision flip probability for first-time and experienced authors at ICLR, 2017-2027

17 December 2026. Written after three independent checks of the plan and a literature sweep, and after the programs were tested on made-up data. Nothing that links author history to scores or decisions has been computed.

## 1. Study information

**Title.** Decision Flip Probability at ICLR for Papers With and Without an Author Already Published at ICLR, NeurIPS or ICML, 2017-2027

**Author.** Trong Hoang Le, FPT University, Ho Chi Minh City, Vietnam

**Question.** At ICLR, is the chance that a paper's decision would change with a different set of reviewers (decision flip probability) different for papers whose authors have no earlier ICLR, NeurIPS or ICML paper than for papers with at least one such author? How much of the difference goes with (a) where the scores sit, (b) how far reviewers are apart at the same mean score, and (c) how the same scores are turned into a decision?

"First-time" refers to these three conferences only, not to a whole career.

**Hypotheses.**

- **H1 (main).** In 2021-2025, flip probability differs between first-time and experienced papers. The test is two-sided. I expect first-time papers to be higher at the same mean score, but the total gap can go either way: if first-time papers score lower on average, more of them sit far from the acceptance line, where decisions rarely flip.
- **H2.** At the same paper quality, the reviewer spread differs between the groups (two-sided).
- **H3.** At the same scores, first-time papers are accepted less often.
- **H4 (descriptive, no test).** Which features of a submission go with a lower flip probability, in each group: band of the mean score, primary area, number of authors, institution prestige and public preprint before review. Levels with fewer than 20 papers in either group are not reported. Code links are not used: OpenReview shows the latest version of a submission, which the authors of accepted papers can still edit.

All results are associations. The wording is "goes with", never "causes".

## 2. What is already known about the data

The data are public and existed before this registration. What I have seen:

- I know the main findings of the studies listed in section 8, including acceptance gaps by institution prestige, country and gender at ICLR.
- I know the ICLR 2027 blog post which says that about 20% of ICLR 2026 submissions had no author who could serve as a reciprocal reviewer, that about a quarter of those were desk-rejected, and that the rest were accepted at about half the usual rate. This group overlaps with first-time papers, so I expect a raw acceptance gap.
- I have computed flip probabilities, score variance shares and decision rules for **all papers together**, 2017-2025, to reproduce Huang (2026). All nine years fall inside the published 95% intervals.
- I have **not** computed any score, decision, spread or flip statistic split by author experience, prestige, career stage, country or gender.

## 3. Data

- **Papers, reviews, decisions:** all ICLR 2017-2027 submissions on OpenReview: scores, confidence, decisions, withdrawn and desk-rejected status, primary area (2023 on).
- **Scores:** official reviews only. In 2017, 22 papers also carry a score from a public comment, which the dataset behind Huang (2026) counts as a review; it is not counted here.
- **Author histories:** DBLP XML dump of 15 December 2026, main-track papers at ICLR, NeurIPS and ICML (from 2022 the NeurIPS volume may also hold datasets and benchmarks papers); OpenReview profiles for career stage and institution.
- **Preprints:** arXiv metadata harvested on 17 December 2026 (2,306,791 records), with the date of the first version.

**Papers used.**

- Main analysis: papers with an accept or reject decision, also if the authors withdrew the paper after the decision (357 papers with scores in 2021-2025). Workshop invitations (2017, 2018) count as rejected, as in Huang (2026).
- Desk rejections are not decisions on scores and are left out, also when the paper has scores. This concerns 32 papers in 2017-2025 and 685 in 2026.
- Desk-rejected papers are counted per group and reported separately.
- The number of papers each group loses at every step (desk rejection, withdrawal, fewer than 4 scores, history not linked) is reported per year. These counts are outcomes split by group, so they are computed only after this is posted.
- Withdrawn papers with scores inform the score model and enter the sensitivity analyses in section 6.
- Papers whose group is unknown (section 4) are left out of the main analysis; they are assigned to each group in turn as a sensitivity analysis.
- Analysis starts only if at least 80% of authorships are linked to DBLP. The dataset has 91.3% overall and at least 81% in every year.

**Group sizes.** Decided papers; 2017-2020 with at least 1 score, from 2021 with at least 4. Counts only, no scores or decisions by group.

| Year | First-time | Experienced | Unknown | First-time share of known |
|---|---|---|---|---|
| 2017 | 92 | 375 | 20 (and 3 with hidden authors) | 19.7% |
| 2018 | 217 | 649 | 56 | 25.1% |
| 2019 | 266 | 1,031 | 126 | 20.5% |
| 2020 | 389 | 1,644 | 180 | 19.1% |
| 2021 | 273 | 1,750 | 64 | 13.5% |
| 2022 | 258 | 1,820 | 47 | 12.4% |
| 2023 | 240 | 2,376 | 57 | 9.2% |
| 2024 | 363 | 3,876 | 104 | 8.6% |
| 2025 | 502 | 6,733 | 157 | 6.9% |
| **2021-2025** | **1,636** | **16,555** | **429** | **9.0%** |
| 2026 | 860 | 10,498 | 331 | 7.6% |

ICLR 2027 has no decisions yet, and the authors of papers under review are hidden. Its part of the analysis is run when both are public.

## 4. Variables

**Group (main definition).** First-time paper: no author has a main-track ICLR, NeurIPS or ICML paper published before. DBLP gives only the year, so "before" means a conference year earlier than the ICLR year. Experienced paper: at least one author has one.

**How an author's history is found.** The label must not depend on the decision on the paper itself. Accepted papers are listed in DBLP and rejected ones are not, so the title of the paper under study is never used to find its authors. An author is matched through the DBLP page named on the OpenReview profile, through earlier accepted ICLR papers of the same profile, and through every DBLP person with the same name. A profile link to a page that DBLP has split into several persons with one name is not trusted, and all persons with that name are considered. If several DBLP persons share the name and only some have an earlier paper, the author is unknown. A paper is experienced if any author is, first-time if all authors are new, and unknown otherwise.

Check on authors whose DBLP identity is known from the title of an accepted paper and who have no DBLP page on their profile: in 2021-2026, 1.1% of those with an earlier paper are labelled new and 0.9% of those without one are labelled experienced (2017-2020: 5.5% and 0.04%).

**Other definitions, each run through the same main analysis:**

1. first author only;
2. earlier papers of the most experienced author: 0, 1-2 and 3-9, each against 10 or more;
3. all authors are students at submission time according to their profiles;
4. no author has an earlier ICLR submission, including rejected ones (2022 on, because submissions before 2021 carry no profile IDs);
5. NeurIPS papers of the year before the ICLR edition not counted, because their acceptance is announced close to the ICLR deadline.

Decided papers with at least 4 scores in 2021-2025 under these definitions:

| Definition | Group 1 | Compared with | Unknown |
|---|---|---|---|
| First author has no earlier paper | 9,041 | 8,257 | 1,322 |
| Most experienced author has 0 / 1-2 / 3-9 papers | 1,636 / 1,928 / 4,280 | 9,327 with 10 or more | 1,449 |
| All authors are students | 125 | 17,597 | 898 |
| No earlier ICLR submission (2022-2025) | 2,457 | 13,772 | 304 |
| Last NeurIPS not counted | 1,852 | 16,284 | 484 |

Only 125 papers have students as their only authors, so that result will have a wide interval and is reported for completeness.

**Outcome, flip probability.** The chance that two separate pairs of reviewers lead to different decisions on the same paper. A pair's two scores become a decision through a logistic rule fitted to the real decisions of that year on the mean score, the standard deviation of the scores and the group; the pair accepts when the fitted probability is at least one half. It is a disagreement between predicted decisions, not an observed second decision.

## 5. Main analysis

### 5.1 Headline: split-half, 2021-2025

For each paper with a decision and at least 4 scores, take every way to choose two disjoint pairs of reviewers. The paper's flip rate is the share of these in which the two pairs decide differently. Average over papers in a group and year, then over years weighted by the number of papers.

- **Main estimate:** the gap (first-time minus experienced), pooled over 2021-2025, the years measured in the same way.
- **Same estimate with one decision rule for both groups**, shown next to it. Fitting a rule per group lets small errors in the rule look like a gap (section 7); one rule removes that, at the price of leaving out part (c) of 5.3.
- ICLR 2026 is reported separately with the same method, because its scores were reset to their values before the rebuttal. Its scores take only even values, which makes a rule per group unstable (standard error about 4 points with random labels, against 1.7 with one rule), so for 2026 the version with one rule is the one interpreted.
- No number is pooled across 2017-2020, 2021-2025, 2026 and 2027.

### 5.2 Flip probability in 2017-2020 and 2027: simulated pairs

In 2017-2020 only 24, 18, 76 and 158 decided papers have at least 4 scores, too few to split by group. In 2027 most papers have exactly 3 (36,469 of 40,458 in a November 2026 snapshot, arXiv 2611.40199), so papers with 4 or more are a selected minority. For each of these years, an ordered probit score model is fitted to all papers with scores. Cutpoints are shared by the groups; mean quality, variance of quality and reviewer spread are separate for each group. The flip probability of two pairs of reviewers is then computed exactly from the fitted model and the decision rule, for the decided papers.

The same model is also run on 2021-2025 and shown next to the split-half estimate. If the two gaps differ by more than 3 points in the pooled 2021-2025 data, the 2017-2020 and 2027 numbers are reported as exploratory. In these years part (c) of 5.3 is exploratory in any case (section 7).

### 5.3 The three parts of the gap

The gap is recomputed after switching each of three things from experienced to first-time papers: (a) the distribution of mean scores, in half-point bands merged until each group has at least 20 papers; (b) the flip rate at the same mean score, which uses each paper's full set of scores and not only their standard deviation; (c) the fitted decision rule. Each part is its average effect over the six possible orders, so the parts add up to the gap. They are reported in points, not as shares of the gap.

Part (c) is a difference between fitted rules. It is not attributed to area chairs, because topic, institution, rebuttal and paper quality can all sit in it.

Part (c) says only how much a different rule changes *flips*. A stricter rule for one group moves the acceptance line without making decisions much less stable, so part (c) can be near zero while acceptance differs. Acceptance at the same scores is therefore tested on its own (H3).

### 5.4 H2: reviewer spread

The log ratio of reviewer spread, first-time to experienced, from the ordered probit model of 5.2, pooled over 2017-2025, weighted by papers; 2026 and 2027 separately.

### 5.5 H3: acceptance at the same scores

Logistic regression of the decision on group, with year-specific terms for mean score, its square and the standard deviation. The result is the average difference in acceptance probability for first-time papers. The main version covers 2021-2025, because 2019-2020 records hold no affiliations, and adds as controls institution prestige in three groups (below), primary area (2023 on) and preprint before review. The version without controls is shown next to it. 2026 and 2027 are shown separately. The gap is never described as "beyond prestige" unless its interval within prestige groups excludes zero.

Prestige of a paper is that of its most prestigious author, from the institution on the OpenReview profile for the submission year: **top 25** (the 25 highest ranked institutions of CSRankings, all areas, world, 2016-2026, read on 17 December 2026), then **industry** (a list of 45 company web domains, the ones with the most authorships at ICLR 2021-2026), then **other**. The lists are in the code. A top 25 limited to the AI areas is used as a check.

| 2021-2025 | Top 25 | Industry | Other | Unknown |
|---|---|---|---|---|
| First-time | 221 | 122 | 1,216 | 77 |
| Experienced | 7,228 | 3,229 | 6,031 | 67 |

Preprint before review: the first arXiv version is dated before the day of the paper's first official review. Papers are matched to arXiv by title, authors and abstract in the same way for all papers, without using decisions. A paper whose title changed may be missed, and the title on OpenReview can be the final one for accepted papers, so the match rate is reported. An arXiv version is found for 56% to 60% of submissions in each year of 2021-2025, and 29% to 37% have one dated before the first review. In 100 papers drawn at random, all 60 matches agree in title or abstract and in authors; of the 21 papers with visible authors and no match, about 5 seem to have a preprint under a changed title, so some papers counted as "no" had one.

Within the top 25 and industry there are few first-time papers, so a gap inside those groups can only be seen if it is large (section 7).

Noisy scores alone can create such a gap: if first-time papers are weaker on average, and area chairs see quality that the scores miss, first-time papers will be accepted less often at the same scores even if the group plays no role. The gap that this mechanism alone would produce is computed from the fitted score model, assuming area chairs know true quality exactly, and is printed next to every H3 result. H3 counts as supported only if it passes the test in 5.6 and the whole 95% interval lies beyond that gap.

### 5.6 Intervals and decision rules

- 95% percentile intervals from 2,000 bootstrap samples of papers within each year; the decision rule is refitted each time, and the score model is moved by one Newton step.
- **H1** is the single main test: supported if the 95% interval of the pooled gap excludes zero both with a rule per group and with one rule for both groups, with the same sign.
- **"Similar"** is claimed only if both 90% intervals lie inside -3 to +3 points, about a tenth of the overall flip probability of 29.6%. Otherwise the result is called inconclusive.
- H2 and H3 are secondary and share a 5% error rate by the Holm method, with p-values from the estimate and its bootstrap standard error. Everything else is exploratory and labelled so.

### 5.7 First step on real data

The first run uses ICLR 2024-2025 only, with the same code. It checks that the linking and the pipeline work. It does not change the hypotheses, definitions or decision rules; any change after it is listed as a deviation.

## 6. Sensitivity analyses

1. One rule for all years with year intercepts, as in Huang (2026); a rule that adds primary area (2023-2025); and a rule that adds prestige (2021-2025).
2. The five other definitions of experience; withdrawals after the decision left out; desk rejections with scores counted as rejected.
3. Withdrawn papers with scores added, with the rule fitted on decided papers; and withdrawn papers counted as rejected in H3.
4. Reviews with confidence 2 or lower removed.
5. Within each prestige group; with exactly 4 reviews and with 5 or more; and with experienced papers weighted to the primary areas of first-time papers of the same year (2023-2025).
6. Bootstrap over last authors instead of papers.
7. Leaving out one year at a time.
8. Wrong links: 185 linked authorships drawn at random were checked against co-authors, titles and careers in DBLP and OpenReview (180 right, 2 wrong, 3 unclear). Twenty of them were checked a second time, separately, with the same answer on all 20 (19 right, 1 wrong). Some DBLP pages mix papers of people with one name, so an author can be given an earlier paper of someone else; this mostly moves new authors into the much larger experienced group. As a test, the group labels of 2% of papers are changed at random.

**Year-to-year patterns (secondary, descriptive).** The group gap in 2017 (single-blind) and 2018 (double-blind), and in 2025, 2026 and 2027 (reciprocal-reviewer rule in 2027). Other things changed in the same years, there is no control venue, and the 2027 rule counts papers at many more venues than the three used here, so no policy effect is claimed. I expect the 2017-2018 intervals to be wide.

## 7. Test on made-up data

The code was run on made-up papers with known differences. Numbers of papers and reviews, score scales and decision rules came from all real ICLR papers of each year together, and the group label was random. Real group labels were used only to count papers.

60 made-up datasets per case, 120 bootstrap samples each. The share of papers in group 1 is the real share of first-time papers of each year, before a last correction to the labels that moved 6 of 1,642 first-time papers to unknown. Gaps in percentage points. "Detected" means that the 95% interval excludes zero.

| Case | Split-half 2021-2025: true gap | mean estimate | interval covers truth | detected | Simulated pairs 2017-2020: true gap | mean estimate | interval covers truth | detected |
|---|---|---|---|---|---|---|---|---|
| No difference | 0.4 | 0.0 | 90% | 5% | 0.1 | -0.3 | 95% | 5% |
| Lower scores only | -5.5 | -5.2 | 97% | 100% | -4.7 | -5.4 | 88% | 100% |
| Reviewer spread 1.2 times wider only | 3.1 | 3.4 | 95% | 88% | 3.2 | 2.7 | 98% | 78% |
| Stricter decision rule only | -0.3 | -1.1 | 82% | 18% | -2.3 | -1.9 | 97% | 48% |
| All three | -2.6 | -3.6 | 88% | 93% | -5.6 | -4.9 | 97% | 100% |

With 60 datasets, a coverage of 95% is itself known only to within about 6 points.

- **False alarms of the main test (H1).** In 400 datasets with no true difference and 500 bootstrap samples, the 95% interval excluded zero in 5.0%, and the mean estimate was 0.1 points.
- **What can be detected in 2021-2025.** The standard error of the gap is about 1.0 point when the decision rules are equal and 1.2 to 1.4 when they differ, so a true gap of about 2.8 points (up to 4.0) is found 80% of the time.
- **"Similar".** With no true difference, the 90% interval lay inside -3 to +3 points, so "similar" could be claimed, in 81% of the 400 datasets for 2021-2025 and in 87% of 60 for 2017-2020. "Similar" is claimed for 2021-2025 only.
- **H2 (2017-2020 data).** A spread ratio of 1.2 was found in every dataset, with a mean estimate of 1.20; false alarms 5% to 8%.
- **H3 without controls.** A stricter rule (6.0 points lower acceptance) was found in every dataset. If first-time papers are only weaker on average, noisy scores and a chair who knows the true quality would create a gap of 5.5 points, which is why that number is printed next to H3.
- **H3 false alarms.** In 400 datasets with no true difference and 2,000 bootstrap samples (version without controls), the 95% interval excluded zero in 5.0%.
- **H3 with prestige.** 200 datasets per case, with the real numbers of papers per prestige group and papers of the top 25 accepted 1.6 points more often, the largest published gap. With no effect of the group itself, the analysis without the prestige control reports a gap of -0.6 points and a false alarm in 13%; with the control, 0.0 points and 4.5%. A gap of 1.2 points at the same scores is found in 40% of datasets and one of 2.5 points in 95%. Inside the top 25 and inside industry the standard error is 1.7 and 2.3 points, so only gaps of about 5 and 7 points would be found there.
- **H3 with all controls.** 200 datasets per case. Prestige, preprint and primary area were drawn with their real shares in every group and year, and papers from the top 25, papers with a preprint and papers of some areas were accepted more often at the same scores. With no effect of the group itself, the analysis without controls reports -1.0 point and a false alarm in 34%; with the controls, 0.0 points and 5%. A gap of 2.6 points at the same scores is found in 96% of datasets. The standard error is 0.7 points.
- **Known weak points.** When the decision rules differ, the split-half gap in 2021-2025 is estimated 0.8 to 1.0 points too low, because a fitted rule moves the acceptance line in steps over scores that take few values. Part (c) has the same problem, with coverage of 78% to 85% in 2021-2025 and 82% to 83% in 2017-2020 when the rules differ. It is exploratory in 2017-2020 and in 2027. This is why H1 must also hold with one rule for both groups.

**One rule for both groups, 2021-2025.** 200 made-up datasets per case, 200 bootstrap samples each. The interval covers the truth in 93% to 97% of datasets in every case, also when the decision rules differ, and the estimate is at most 0.3 points off.

| Case | True gap | Mean estimate | Interval covers truth | Detected |
|---|---|---|---|---|
| No difference | -0.1 | 0.0 | 94% | 6% |
| Lower scores only | -5.4 | -5.3 | 97% | 100% |
| Reviewer spread 1.2 times wider only | 3.1 | 3.2 | 93% | 93% |
| Stricter decision rule only | -0.1 | -0.1 | 93% | 7% |
| All three | -2.5 | -2.2 | 94% | 69% |

The programs for the main analysis and for section 6 are written and were run on the real papers with random labels.

## 8. Studies

Main findings known before registration, from the full text or the abstract:

- Huang 2026, arXiv 2610.06591: review noise at ICLR 2017-2025, no author groups.
- Ibrahim, Rahwan and Zaki 2026, arXiv 2607.26280: acceptance at matched scores by prestige, country and gender.
- Sun, Danfa and Teplitskiy 2022, arXiv 2101.02701: ICLR before and after double-blind review.
- Seeber and Bacchelli 2017, Scientometrics: newcomers under single-blind review.
- Beygelzimer et al. 2023, arXiv 2306.03262, and Cortes and Lawrence 2021: NeurIPS consistency experiments.
- Stelmakh, Shah and Singh 2019: false bias in matched-score tests when scores are noisy.
- Chen et al. 2024; Tran et al. 2020; Jung et al. 2025, arXiv 2509.25701; Arbuzov, Bei and Mosbacker 2026, arXiv 2611.40199; Tomkins et al. 2017.
- Zhao et al. 2026, arXiv 2609.11983: ICLR 2026 ratings and author reputation.
- Zhang et al. 2022, arXiv 2211.06398: acceptance at the same score by citation reputation, ICLR 2017-2022.
- Xu et al. 2026, arXiv 2607.27209: acceptance at the same score by research area.
- Arbuzov, Mosbacker and Bei 2026, arXiv 2611.01076: simulation of the ICLR 2027 submission limit.
- Kargaran et al. 2025, arXiv 2511.15462: rebuttals and reviewer disagreement.
- Jie, Chu and Wang 2026, Research Square 10069566: career stage, affiliation and ICLR outcomes.
- Xing and Brian 2026, arXiv 2608.01476: share of ICLR submissions and authors without an accepted paper.
- Manzoor and Shah 2021, arXiv 2010.15300: ICLR ratings by author country, 2017 to 2018.
- Bharadhwaj et al. 2020, arXiv 2007.00177, and Elazar et al. 2024, arXiv 2306.13891: preprints and ICLR acceptance by author citations.

The sweep (51 works opened, 16 December 2026) found no study that reports flip probability by author group, or reviewer spread or acceptance at the same score by earlier publication history. It is repeated before the paper is written.

## 9. Ethics and sharing

Public data only. Results are reported for groups; no author or paper is named. Code and derived data without names are released with the paper.

## 10. Programs

The programs for sections 5 and 6 were finished before this registration and are kept under version control (commit ae4181bab8c84f1b1d85ae9daad6462c83eb1d17). They stop if real group labels are requested before this registration has an address. They are released with the paper. Any later change is listed as a deviation.

For the 2026 and 2027 editions: ICLR 2026 scores are 0, 2, 4, 6, 8 or 10, with 3.9 reviews per decided paper. ICLR 2027 scores run from 1 to 4, with 3.1 reviews per paper, and are not final. The 2027 part is run when its decisions and authors are public.
