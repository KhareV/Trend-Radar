# Candidate digest 807fb8a47cbd4e854d76a576854e77310a8ae167f6d4819234ee91ab4801217f — SUPERSEDED, not evidence for the final digest

* Backend full suite on this digest: **2,937 of 2,937 executed, 0 failures, 0 errors, 0 skipped**, source unchanged (kept in `backend-final/`).
* The frontend matrix was started on it and **aborted by me** (process tree stopped by PID) after the independent security re-review returned **FAIL**: one MANDATORY finding — a hostile `.git/config` setting `core.worktree` redirects git to another tree, so an added file is absent from both the file list and the digest with no blocker (reproduced by the reviewer). Nine further RECOMMENDED findings. The partial frontend output is kept as-is.
* The candidate was therefore repaired and re-frozen; **nothing recorded here is used as evidence for the new digest.**
