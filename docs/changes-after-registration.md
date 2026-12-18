# Changes to the code after registration

The code registered on OSF is tag `registration-code`. Changes made after it:

1. **18 December 2026, data loading only.** `src/cloud_export.py` writes the analysis papers without paper IDs or author names (IDs become row numbers in random order, last authors become numbers), and `real_papers()` reads that copy when it exists, so the long runs can go to the cloud. The sensitivity analysis with reviews of confidence 3 or higher reads those scores from the same copy. No step of the analysis changed. On ICLR 2024-2025 with 20 bootstrap samples, every point estimate was the same as with the original data (largest difference 2e-16).
