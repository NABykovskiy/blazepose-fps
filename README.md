# BlazePose: Frame Rate and Temporal Event Localization

A small reproducible study of how reducing input FPS affects motion event detection and temporal localization. The study uses a single model: **BlazePose GHUM Full** through MediaPipe Tasks. Audio is not included. The manuscript is drafted in Russian and translated into English for conference submission; this README is maintained in English.

**Status:** exploratory study. Street Jazz has author-reviewed interval annotations. The two hip-hop clips were evaluated on December 9, 2026 against a **mixed-provenance reference**: part of the first hip-hop clip reflects the author's answers, while most hip-hop intervals and all second-clip intervals are conservative AI visual candidates that the author has not confirmed. These hip-hop numbers are provisional and must be reported with that caveat. Results from three dance clips do not establish a universal "optimal FPS".

## Project Structure

```text
scripts/        model runner, event detector, auditing, evaluation, plotting, frame export
tests/          automated tests
configs/        run settings, evaluation protocol, and source metadata
annotations/    event candidates, human review records, and frozen reference annotations
results/        raw run outputs and source snapshots; execution logs in logs/
evaluations/    metrics, validation reports, and figures
review_frames/  source frames for visual annotation review
models/         local model artifact (excluded from Git)
```

The project root contains this README and the dependency files. The local `.venv/` and `.runtime/` directories are excluded from Git. Run the commands below from the project root.

After the directory reorganization, all 94 tests passed; repeated evaluation and phase summaries were byte-identical to the saved numerical results. Archived source snapshots, annotations, results, and review frames were left unchanged during the reorganization.

## Completed Runs — December 8, 2026

**40 conditions:** 28 FPS/phase combinations for Street Jazz, plus six FPS settings at phase 0 for each of the two hip-hop clips. All conditions passed auditing with a full replay of the event detector. At that stage, 90 automated tests and the dependency check passed; repeated evaluation produced byte-identical numerical CSV/JSON outputs.

For Street Jazz, **18 reference events remain eligible: 8 left and 10 right**. E01 is excluded near the start of the analysis window, and E20/U03 near an uncertain interval. Eligible durations are 13.5502 s for the left side and 18.2328 s for the right side: the domains differ by side but remain identical across all FPS settings, phases, and tolerances.

Medians across all phases at each FPS, with both sides combined:

| FPS | Phases | F1 at 200 ms | F1 at 50 ms | Error bounds*, ms |
|---:|---:|---:|---:|---:|
| 59.94 | 1 | 0.848 | 0.848 | 2.4–46.5 |
| 29.97 | 2 | 0.898 | 0.898 | 5.4–53.8 |
| 19.98 | 3 | 0.914 | 0.857 | 9.4–62.6 |
| 14.99 | 4 | 0.914 | 0.840 | 13.1–64.6 |
| 9.99 | 6 | 0.914 | 0.686 | 25.3–79.6 |
| 5.00 | 12 | 0.848 | 0.333 | 69.1–123.3 |

\* Separate phase medians of the lower and upper bounds on the **mean absolute error of matched events at a 200 ms tolerance**; not a confidence interval. The sets of matched events may differ between conditions.

For this clip, F1 varies non-monotonically at the larger tolerance, while the stricter tolerance better reveals the loss of temporal localization accuracy at low FPS. This does not demonstrate that 10–20 FPS outperforms the original 60 FPS, nor does it justify generalization to other recordings.

Key outputs:
- [Final metrics](evaluations/20261208T141732.940144Z/metrics.csv), [primary results in JSON](evaluations/20261208T141732.940144Z/primary_results.json), [audit and data provenance](evaluations/20261208T141732.940144Z/manifest.json).
- [Phase summary](evaluations/20261208T141732.940144Z/figures_20261208T141744.215792Z/phase_summary.csv), [primary figure](evaluations/20261208T141732.940144Z/figures_20261208T141744.215792Z/jazz_d01_primary.svg), [tolerance sensitivity](evaluations/20261208T141732.940144Z/figures_20261208T141744.215792Z/jazz_d01_tolerances.svg).

To repeat the evaluation of these exact saved runs:

```powershell
.\.venv\Scripts\python.exe scripts/evaluate_events.py results/20261207T141309.830545Z results/20261208T140321.883605Z results/20261208T141014.374913Z
```

The directory `evaluations/20261208T141744.873000Z` contains a verification repeat of the same evaluation; `20261208T141123.612230Z` is a preliminary phase-zero-only evaluation performed before the audit was strengthened. Use the final version linked above for the manuscript.

## Hip-Hop Results — December 9, 2026

The [hip-hop reference](annotations/hiphop_reference_v1.json) was frozen only after reviewing every source frame of both analysis windows. It records **45 candidate events and 15 exclusion masks for `hiphop_d22`**, and **15 candidate events and 9 exclusion masks for `hiphop_d23`**. The fixed 200 ms guard leaves **44 eligible events for `hiphop_d22`** (19 left, 25 right) and **10 eligible events for `hiphop_d23`** (5 left, 5 right). One d22 event falls inside a turn mask and five d23 edge or turn events are excluded by the same rules.

Only 15 `hiphop_d22` events derive from the author's statements (13 with explicit frame brackets or last-below frames); the remaining 30 d22 events and all 15 d23 events are AI visual candidates that have **not** been human-confirmed. Eligible durations are 19.54 s (left) and 18.91 s (right) for `hiphop_d22`, and 20.16 s (left) and 20.99 s (right) for `hiphop_d23`.

Each FPS setting has a single phase (phase 0) per clip, so the table reports the observed value, not a median across phases:

| Clip | FPS | F1 at 200 ms | F1 at 50 ms | F1 at 100 ms | Error bounds*, ms |
|---|---:|---:|---:|---:|---:|
| `hiphop_d22` | 59.94 | 0.989 | 0.966 | 0.989 | 0–50.1 |
| `hiphop_d22` | 29.97 | 0.965 | 0.941 | 0.965 | 0–66.7 |
| `hiphop_d22` | 19.98 | 0.952 | 0.929 | 0.952 | 0–66.7 |
| `hiphop_d22` | 14.99 | 0.952 | 0.857 | 0.952 | 0–83.4 |
| `hiphop_d22` | 9.99 | 0.902 | 0.707 | 0.902 | 16.7–83.4 |
| `hiphop_d22` | 5.00 | 0.767 | 0.411 | 0.521 | 33.4–100.1 |
| `hiphop_d23` | 59.94 | 1.000 | 1.000 | 1.000 | 0–66.7 |
| `hiphop_d23` | 29.97 | 1.000 | 1.000 | 1.000 | 0–66.7 |
| `hiphop_d23` | 19.98 | 1.000 | 0.900 | 1.000 | 0–66.7 |
| `hiphop_d23` | 14.99 | 0.947 | 0.842 | 0.947 | 0–100.1 |
| `hiphop_d23` | 9.99 | 0.889 | 0.556 | 0.778 | 33.4–116.8 |
| `hiphop_d23` | 5.00 | 0.667 | 0.133 | 0.267 | 100.1–200.2 |

\* Median of the lower and upper bounds on the mean absolute error of matched events at 200 ms, both sides combined; single phase per condition. High scores partly reflect wide annotation brackets that absorb timing differences, so they are **not** evidence of better true localization than the Street Jazz results.

Key outputs:
- [Hip-hop metrics](evaluations/20261209T072207.297512Z/metrics.csv), [eligibility with mask closure](evaluations/20261209T072207.297512Z/eligibility.json), [audit and provenance](evaluations/20261209T072207.297512Z/manifest.json).
- [Phase summary](evaluations/20261209T072207.297512Z/figures_20261209T072256.660891Z/phase_summary.csv), [`hiphop_d22` figure](evaluations/20261209T072207.297512Z/figures_20261209T072256.660891Z/hiphop_d22_primary.svg), [`hiphop_d23` figure](evaluations/20261209T072207.297512Z/figures_20261209T072256.660891Z/hiphop_d23_primary.svg).

To repeat this evaluation:

```powershell
.\.venv\Scripts\python.exe scripts/evaluate_events.py results/20261208T140321.883605Z --reference annotations/hiphop_reference_v1.json
```

## What Is Measured

An event occurs when the anatomical left or right wrist crosses the height of its same-side shoulder **from below to at or above shoulder level in the image plane**. Holding the wrist above the shoulder does not count as a new event; torso movement can also cause a crossing. This is not an evaluation of 3D hand position.

- The source frame rate is exactly `60000/1001` FPS. Subsampling factors `1, 2, 3, 4, 6, 12` yield approximately `59.94, 29.97, 19.98, 14.99, 9.99, 5.00` FPS.
- A frame is retained when `frame_index % factor == phase`; indices are zero-based in the original video. The video is neither re-encoded nor slowed down.
- Each condition uses a **new** PoseLandmarker and independently processes its retained frame sequence, rather than subsampling previously estimated landmarks.
- Settings: `VIDEO` mode, CPU, Full model, one person, model thresholds of `0.5`, and a 1 s warmup. Original timestamps are preserved; the API receives timestamps rounded to the nearest millisecond, with half-millisecond ties rounded up.
- `VIDEO` mode includes tracking and built-in temporal smoothing. No external smoothing or interpolation is applied: the study evaluates the complete temporal pipeline, not the neural network in isolation.
- Shoulder, wrist, and hip landmarks must have visibility/presence ≥ 0.5. The detector rearms when the wrist is below the shoulder by 0.05 of the shoulder-to-hip length; the minimum interval between events is 0.2 s. Missing or invalid landmarks reset the crossing state.
- The automatic event time is assigned to the first retained frame at or above shoulder level. Both frames bracketing a crossing must lie inside the half-open analysis window.

## Data and Usage Rights

Original MP4 files from the [AIST Dance Video Database](https://aistdancedb.ongaaccel.jp/):

| ID | File | Analysis window, s |
|---|---|---|
| `jazz_d01` | `gJS_sFM_c01_d01_mJS3_ch04.mp4` | `[12, 32)` |
| `hiphop_d22` | `gMH_sFM_c01_d22_mMH3_ch04.mp4` | `[6, 30)` |
| `hiphop_d23` | `gMH_sFM_c01_d23_mMH3_ch11.mp4` | `[10, 34)` |

The videos are stored outside the repository; local runs used `C:\Users\user\Desktop`. Do not trim or re-encode the originals: their timelines and SHA-256 hashes are part of the reproducibility checks.

Before use, comply with the [AIST terms](https://aistdancedb.ongaaccel.jp/terms_of_use/) and application requirements; the author's completion of that application has not been confirmed here. Do not publish videos, extracted frames, or overlays without permission; also check whether the terms permit publication of derived data. Cite: Tsuchida et al., *AIST Dance Video Database: Multi-genre, Multi-dancer, and Multi-camera Database for Dance Information Processing*, ISMIR 2019. Source URLs, licenses, model details, and limitations are recorded in `configs/assets.json`.

## Installation (Windows / PowerShell)

```powershell
cd C:\Users\user\VsCodeProjects\blazepose-fps-study
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
.\.venv\Scripts\python.exe scripts/fetch_model.py
```

The final command **explicitly downloads** the pinned model artifact and verifies its size and SHA-256 hash. The experiment runner itself does not download anything. Direct dependencies are listed in `requirements.txt`; the exact package set used is recorded in `requirements-lock.txt`.

Locally tested on Windows x64 with Python **3.15.2** and MediaPipe **1.3.0**. Python 3.15 is outside MediaPipe's published support range of 3.9–3.14: successful local tests do not imply official compatibility. For a new environment, prefer a supported version such as 3.14; that environment has not been separately tested here. Changing Python or the platform may affect results, so retain the new run manifest.

Images are processed locally; upstream MediaPipe reports possible collection of performance and usage metrics. Fully offline, network-free operation has not been established.

## Running and Reproducing the Experiment

Run all commands below from the project root using the same virtual-environment Python.

```powershell
$py = ".\.venv\Scripts\python.exe"
$videos = "C:\Users\user\Desktop"

# Street Jazz only: six FPS settings, phase zero.
& $py scripts/run_pilot.py --video-dir $videos

# Alternatively, all three clips: six FPS settings, phase zero.
& $py scripts/run_pilot.py --video-dir $videos --clip jazz_d01 --clip hiphop_d22 --clip hiphop_d23

# Additional nonzero phases for Street Jazz only.
& $py scripts/run_pilot.py --video-dir $videos --config configs/phase_offsets.json
```

Choose **one** of the first two options for a new experiment. The phase extension adds 22 conditions; together with the six phase-zero conditions, this covers all 28 `(factor, phase)` pairs for Street Jazz. For factor `k`, phases range from `0…k−1`; phases invalid for that factor are skipped. Detector parameters remain unchanged. Phases of the same video are repeated measurements, not independent participants.

Each run prints `RUN_DIRECTORY` and creates a new `results/<UTC>/` directory. To audit and evaluate completed runs:

```powershell
# Replace these placeholders with the actual paths printed by your runs.
$baseRun = "results/<base-run UTC>"
$phaseRun = "results/<phase-extension UTC>"
& $py scripts/audit_results.py $baseRun
& $py scripts/audit_results.py $phaseRun
& $py scripts/evaluate_events.py $baseRun $phaseRun

# Use EVALUATION_DIRECTORY printed by the preceding command.
$evaluation = "evaluations/<evaluation UTC>"
& $py scripts/plot_evaluation.py $evaluation
```

`audit_results.py` checks the frame sampling grid, including warmup, timestamps, landmarks, and validity flags. It replays the detector from the saved landmarks and compares the complete event sequence. Its `audit.json` is created once, without overwriting an existing file. The evaluator also performs the audit but does not modify the original runs. A full audit requires the local `landmarks.csv` files: these are excluded from Git and must be regenerated by rerunning inference after cloning.

New runs do not overwrite previous results. Repeating `evaluate_events.py` creates a new evaluation directory and records input hashes, including landmark data. Before phases are combined, the evaluator checks compatibility of the model, detector parameters, warmup, computational code, packages, and environment. Changes limited to the project root location, JSON writing, or descriptive parameter status are not treated as changes to inference. Do not include multiple repeats of the same `(clip, factor, phase)` in one phase report: the plotting script rejects such duplicates. Older evaluations without compatibility records must be rerun with the current evaluator.

## Manual Annotation and Evaluation Rules

**The annotations were manually reviewed and corrected by the author; preliminary marks were prepared with AI assistance.** This is neither independent blinded annotation nor an inter-rater agreement study.

- `annotations/jazz_d01_ai_v1.json` contains the initial visual candidates; `annotations/jazz_d01_human_review_v1.json` records the author's answers and confirmation of review.
- `annotations/reference_v1.json` is the frozen evaluation reference: 20 candidate events and six conservative exclusion intervals. Some events are excluded by boundary rules rather than counted as misses.
- `configs/evaluation_protocol.json` fixed the rules **before comparing event times**. Aggregate pilot event counts were already known, so this is not preregistration.

For hip-hop, the provenance differs and is recorded separately:

- `annotations/hiphop_d22_review_request_01.json` … `_06.json` store the author's answers for specific frame windows of `hiphop_d22`, including six explicit adjacent-frame crossing confirmations and one confirmed unresolved window (frames 609–611, never re-asked).
- `annotations/hiphop_d22_ai_early_v2.json`, `annotations/hiphop_d22_ai_late_v2.json`, and `annotations/hiphop_d23_ai_review_v2.json` are **source-only AI visual annotations**. They cover every frame of both analysis windows, but they are not human-confirmed labels.
- `annotations/hiphop_reference_v1.json` merges these records without upgrading AI marks: each event keeps `provenance` and `timing_status`, unresolved windows stay side-specific exclusion masks, and `human_reviewed` remains false where the author did not answer. `scripts/build_hiphop_reference.py` verifies the saved record hashes and rebuilds the reference deterministically.

The hip-hop reference is not an independently validated ground truth. Report its F1 values as conditional on conservative intervals and on the retained subset after guard removal.
- The primary matching tolerance is **200 ms**, with sensitivity analyses at **50 and 100 ms**. Tolerance applies to distance from the annotation interval, not its midpoint.
- The same 200 ms guard applies across all FPS settings, phases, and tolerances: at clip boundaries, around uncertain intervals for the same side, and iteratively around excluded events until the exclusion set stabilizes. The evaluation domain depends only on annotations, not model confidence. An eligible event missed by the model remains an FN.
- Matching is chronological, one-to-one, and performed separately for each side: first maximize the number of pairs, then minimize total distance to the reference intervals. Remaining ties are resolved by the lexicographically earliest sequence of index pairs.
- Outputs include TP/FP/FN, precision, recall, F1, and bounds on mean/median absolute timing error **for matched events only**. For prediction `p` and reference interval `[a,b]`, the lower bound is `max(a−p,0,p−b)` and the upper bound is `max(|p−a|,|p−b|)`. These bounds are conditional on the accepted annotations; they are **not confidence intervals or exact physical errors**.
- Undefined metrics are `null` in JSON and empty fields in CSV. Videos without a reviewed reference are marked `not_evaluated_no_reviewed_reference`, rather than assigned zero accuracy.

Do not replace annotation intervals with point timestamps. For U03, the author identified frame 1095; the working interval 1092–1095 does not establish that every intervening frame was reviewed or that the exact crossing is known. It remains part of the annotation provenance even though it is excluded by the guarded domain.

The existing frozen reference does not need to be rebuilt. To check reconstruction from the source records, write to a **new** file:

```powershell
& $py scripts/build_reference.py --output annotations/reference_rebuilt.json
```

The builder is deliberately tied to this version of the review decisions. New decisions require a new reference/protocol version, not silent edits to existing files. The reference records SHA-256 hashes of the initial annotations, human review, protocol, and builder. Following the script relocation, rebuilding differs only in the builder hash because its paths were updated; the original builder is preserved in archived snapshots, and the frozen reference is not rewritten.

The hip-hop reference has its own builder and refuses to overwrite an existing file:

```powershell
& $py scripts/build_hiphop_reference.py
```

It checks the six human records, the three AI annotation files, and the protocol hash before writing. If any of those change, create a new reference version instead of editing `hiphop_reference_v1.json`.

## Output Files

- `results/<UTC>/manifest.json`: configuration, video/model/source SHA-256 hashes, versions, and status. `source/` is a flat snapshot of scripts, tests, configurations, dependencies, and the candidate table. In new runs, `source_locations` maps each snapshot filename to its project-relative path; copy files to those paths to reconstruct the directory layout. Duplicate basenames are rejected, and old snapshots remain unchanged.
- `results/<UTC>/<clip>_kNN_pNN/`: `frames.csv`, `landmarks.csv`, `events.csv`, metadata, and technical summaries. Their `accuracy_evaluated: false` describes the original inference stage, not the absence of a subsequent separate evaluation.
- `evaluations/<UTC>/metrics.csv`: all sides, tolerances, and conditions. `primary_results.json`: primary tolerance, both sides combined.
- The same evaluation directory contains `details.csv` with every TP/FP/FN, `exclusions.csv`, `eligibility.json` with eligible reference events and side-specific evaluation durations, and a manifest with hashes and an evaluator snapshot.
- `evaluations/<UTC>/figures_<UTC>/`: PNG/SVG figures, `phase_summary.csv`, the plotting script, and a manifest. Min–max ranges describe phase sensitivity **within that clip**, not population-level statistical uncertainty. Interpret error bounds and their phase medians alongside recall/FN.

Reproduction requires the same original videos, model, configuration, reference annotations, and software environment. Byte-identical inference on different hardware is not guaranteed. Code and numerical results are saved locally; commits and GitHub publication are not performed automatically. `.gitignore` excludes videos, the model, extracted images, the virtual environment, logs, and raw landmarks; SVG plots contain no video frames.
