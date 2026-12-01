# Clause-grounded contract report evaluation

Five synthetic English agreements contain ten numbered clauses. Five findings spread across four agreements have exact gold clause/category pairs. The fifth agreement is a negative control. The gold labels live in cases.json. Only the clause text is rendered into the PDFs. These labels record the benchmark author's intended issues; no practitioner reviewed them.

The CI job seeds PDFs in an S3-compatible fixture, submits each contract to the tenant-scoped review API, waits for the real worker's generated report and stores the original report together with its scoring decisions in the contract-quality-report artifact. It uses Qwen2.5:1.5b on CPU. Model output can vary between runs. The job checks that each input produced a report. A green job describes a completed measurement.

## Interpretation

- A match requires the gold clause ID and a recognized category phrase in the same sentence or line of the final report's risk section. Each distinct cited clause/category pair counts once per contract.
- Misses are gold pairs absent from the recognized output. Extra recognized cited pairs are false positives within this fixture. Recognized mentions without a citation are reported separately and count against cited precision.
- Precision is matches divided by matches, extra pairs and uncited mentions combined. Recall is matches divided by the five gold pairs.
- The lexical scorer does not resolve negation, paraphrases, multi-clause associations or legal meaning. Unclassified text is retained for manual review and excluded from precision. It can contain additional false alarms. Check raw text when comparing models or interpreting a zero.
- Reproduce with the “Evaluate cited contract risks” workflow. It provisions temporary private credentials for the API; no external LLM key is needed. Inspect both the job summary counts and the raw JSON artifact. Run the scorer-only tests with `python -m unittest discover -s evals/contracts -p test_scoring.py`.
