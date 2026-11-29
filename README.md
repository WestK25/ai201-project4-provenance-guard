# Provenance Guard

## Project Overview

Automated "AI or human?" verdicts are usually opaque: one score, no explanation and no way to contest it. Provenance Guard is a Flask API built around the opposite principle, that an authorship estimate should be transparent and contestable. For each submission it:
- combines three independent signals: an LLM judgement from Groq (50%), structural stylometry (30%) and lexical repetition (20%);
- labels a result *likely AI* or *likely human* only past conservative thresholds (≥ 0.85 and ≤ 0.20), and otherwise says it is uncertain;
- returns every signal score and the reason for any uncertainty;
- logs every decision;
- lets the creator appeal, which moves the item to `under_review` while preserving the original decision.

Submissions are rate-limited to 10 per minute.

I specified the three-signal design, the conservative thresholds, the confidence formula, SQLite storage and the testing requirements in my project brief, then used Codex to implement them. The result is a local prototype with 53 offline tests and a recorded live run against Groq.

This is a style-based estimate, not proof that a particular person or model wrote something. I would not use it alone to make an academic or disciplinary decision. The certificate feature records an attestation; it does not independently establish identity or authorship.

## Setup

From the course directory, I can run:

```bash
cd "Project 4/ai201-project4-provenance-guard"
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
# Set GROQ_API_KEY in .env with a local editor; do not print or commit it.
python app.py
```

After the first setup, I activate the existing environment and run `python app.py`; I keep my configured `.env`. The `.env.example` file contains a credential placeholder, so each installation needs its own local Groq key. The full tested dependency versions are also saved in [requirements-lock.txt](requirements-lock.txt).

The server binds to **http://127.0.0.1:5050** with debug mode off. `/dashboard` shows stored analytics; `/health` checks application/database availability. `PORT` changes the listening port, and `DATABASE_PATH` can select an isolated SQLite file. The tested environment uses a local `.venv.nosync` directory with a `.venv` symlink to avoid cloud eviction; these runtime paths are ignored.

I use `GROQ_MODEL=openai/gpt-oss-120b` by default. The original handout specified Llama 4 Scout, which is no longer available on Groq's ordinary service tiers. I used the documented replacement so the project remains functional; this changes model availability, not the architecture or objectives. [Groq deprecation notice](https://console.groq.com/docs/deprecations). A different configured model must support the JSON schema request; an API failure is reported as unavailable evidence, never a confident verdict.

Unit tests run without internet access:

```bash
python -m unittest discover -s tests -v
```

Live testing is separate and makes real Groq requests. New output paths preserve the existing evidence:

```bash
python scripts/live_validation.py --output evidence/live_validation_repeat.json
python scripts/live_validation.py --boundary-only --output evidence/ai_boundary_repeat.json
python scripts/check_project.py
```

The live runner uses a temporary SQLite database and stops its HTTP server after the run. The normal application's database starts empty under `instance/`; test data is not silently loaded into normal use.

## Architecture

```mermaid
flowchart LR
    A[POST /submit or /submit-metadata] --> B[Validate typed input]
    B --> C[Groq semantic signal]
    B --> D[Deterministic structural signal]
    B --> E[Deterministic lexical signal]
    C --> F[50/30/20 ensemble]
    D --> F
    E --> F
    F --> G[AI likelihood + confidence + guarded attribution]
    G --> H[Exact transparency label]
    H --> I[(SQLite content + original decision + audit event)]
    I --> J[JSON response]
    K[POST /appeal] --> L[Validate ID and reasoning]
    L --> M[Preserve original decision; set under_review]
    M --> I
    I --> N[GET /log and /analytics]
    N --> O[HTML dashboard]
```

I kept detector functions and ensemble arithmetic separate from Flask routes. `storage.py` uses parameterized SQL, foreign keys, and transactions. A submission and its classification event are stored together; an appeal and its status change are also atomic. The application preserves the original decision JSON and event snapshot. This is application-level history, not a cryptographically tamper-proof database.

## API Endpoints

| Method and route | Input / result |
|---|---|
| `GET /` | Application name and navigation links. |
| `GET /health` | Database health, configured model, key-present boolean, and rate-limit configuration; no secret value. |
| `POST /submit` | `text`, `creator_id`; returns HTTP 201, content UUID, attribution, confidence, label, all scores/metrics, status, and optional credential. |
| `POST /submit-metadata` | `creator_id`, `title`, `description`, `tags`, `process_notes`; returns the same decision fields for content type `metadata`. |
| `POST /appeal` | `content_id`, `creator_reasoning`; returns HTTP 201 and an appeal receipt with status `under_review`. |
| `GET /log` | Classification and appeal events; optional `?content_id=<uuid>` filter. |
| `POST /verify-human` | `creator_id`, boolean `authorship_attestation`, and `creation_process`; returns a prototype credential. |
| `GET /analytics` | Attribution counts, appeal rate, average confidence, and content-type counts. |
| `GET /dashboard` | HTML view of the same actual SQLite metrics. |

Example request from a separate terminal while the app is running:

```bash
curl -s http://127.0.0.1:5050/submit \
  -H 'Content-Type: application/json' \
  -d '{"creator_id":"example-creator","text":"I tried the new trail after work yesterday. Halfway up, my shoelace broke. I borrowed a spare from my neighbor and finally reached the overlook before sunset."}'
```

I validate JSON object types, required fields, blank values, UUIDs, and size limits. Text is limited to 12,000 characters; creator IDs to 128 characters with a restricted character set. Metadata tags must be a distinct list of 1–20 nonempty strings. Bad input returns 400, unknown appealed content returns 404, large request bodies return 413, and rate limiting returns 429. Storage failures return a safe 503 response. Unexpected exceptions produce a generic 500 without a stack trace in the response.

## Detection Signals

### Semantic signal — 50%

I use `GroqSignal.score` in [detectors.py](detectors.py) with the saved [semantic prompt](prompts/semantic.txt). It considers specificity, generic exposition, rhetorical patterns, and overall voice. I chose this signal because it can consider meaning beyond counts. I request strict structured JSON, and my code validates the returned score and explanation. [Groq structured-output documentation](https://console.groq.com/docs/structured-outputs).

The LLM cannot observe the actual writing process. Formal human prose, translation, prompt injection, and edited AI output can mislead it. A missing key, API failure, or malformed/out-of-range response yields score 0.5, `status: failed`, and a recorded error code. I force the final attribution to uncertain in that case and keep the failure visible in the audit record.

### Structural stylometry — 30%

`structural_signal` measures sentence count, mean length, population variance, coefficient of variation, punctuation density, and comma/semicolon/colon clauses per sentence. I calculate:

- `uniformity = clip(1 - sentence_length_cv / 0.8)`
- `sustained_length = clip((mean_sentence_length - 6) / 20)`
- `clause_density = clip(clauses_per_sentence / 2)`
- `raw = 0.5 * uniformity + 0.3 * sustained_length + 0.2 * clause_density`
- `score = 0.5 + min(1, sentence_count / 3) * (raw - 0.5)`

Here `clip` limits a value to 0–1. Punctuation density is exposed for inspection; the scored punctuation feature is clause density. I chose these transparent structural measurements to make regular sentence geometry inspectable. Short samples are shrunk toward neutral. Academic prose, reports, sentence fragments, and poetry are important blind spots. The constants are heuristic design choices, not learned or scientifically validated detector coefficients.

### Lexical/repetition signal — 20%

`lexical_signal` measures type-token ratio, repeated word-trigram fraction, and discourse-marker density. It uses no sentence-length or punctuation features. The complete marker list is in [detectors.py](detectors.py).

- `low_diversity = clip((0.85 - type_token_ratio) / 0.5)`
- `repetition = clip(repeated_trigram_fraction / 0.3)`
- `marker_score = clip(marker_count / token_count * 25)`
- `raw = 0.4 * low_diversity + 0.3 * repetition + 0.3 * marker_score`
- `score = 0.5 + min(1, token_count / 40) * (raw - 0.5)`

Empty input is handled safely inside the functions, although the API rejects it. I chose vocabulary and phrase repetition to complement structure. Type-token ratio depends on length, domain vocabulary repeats naturally, and human poetry can be highly repetitive. A marker list can also be evaded. These lexical cues do not prove AI generation.

## Ensemble and Confidence Scoring

I kept the brief's exact weights and formula:

```text
ai_likelihood = 0.50*llm_score + 0.30*structural_score + 0.20*lexical_score
confidence = 2 * abs(ai_likelihood - 0.5)
```

| AI likelihood | Attribution |
|---|---|
| >= 0.85 | `likely_ai` |
| <= 0.20 | `likely_human` |
| Otherwise | `uncertain` |

I use the higher AI threshold to reduce false accusations of human creators. Conflicting signals generally move the weighted score toward uncertainty. The signals can be correlated, so I do not interpret them as independent witnesses. Confidence is distance from 0.5, not an empirical probability that the verdict is correct. Because the thresholds are asymmetric, an uncertain attribution may still have a moderately large confidence number.

Inputs with fewer than 20 prose word tokens or a failed LLM signal are forced to uncertain. The arithmetic likelihood and confidence remain visible alongside `uncertainty_reasons`; the guard never hides a failure behind a confident attribution.

These are actual HTTP/Groq results, rounded only for display:

| Style probe | LLM | Structure | Lexical | AI likelihood | Confidence | Attribution |
|---|---:|---:|---:|---:|---:|---|
| clearly_ai_like | 0.7500 | 0.4546 | 0.3000 | 0.5714 | 0.1428 | uncertain |
| casual_human_like | 0.1500 | 0.1930 | 0.0000 | 0.1329 | 0.7342 | likely_human |
| formal_human_style | 0.6500 | 0.5484 | 0.0000 | 0.4895 | 0.0210 | uncertain |
| edited_ai_like | 0.2000 | 0.3996 | 0.0125 | 0.2224 | 0.5553 | uncertain |
| Additional synthetic boundary | 0.8500 | 0.9850 | 1.0000 | 0.9205 | 0.8410 | likely_ai |

The casual passage is my high-confidence example: AI likelihood **0.1329**, confidence **0.7342**, `likely_human`. The formal passage is my lower-confidence example: AI likelihood **0.4895**, confidence **0.0210**, `uncertain`. The synthetic boundary case independently exercised `likely_ai`; it was added after the first live batch did not reach that branch. These are style probes and a deliberately constructed diagnostic, not an authorship accuracy benchmark.

## Transparency Labels

### High-confidence AI

This content is likely AI-generated. Multiple signals indicate strong AI involvement, but automated detection can be wrong. The creator may appeal this result.

### High-confidence human

This content is likely human-written. Multiple signals indicate strong evidence of human authorship, although automated detection cannot prove authorship with certainty.

### Uncertain

We could not confidently determine whether this content was written by a human or generated by AI. This result should not be treated as proof of authorship.

These exact strings are in [labels.py](labels.py) and [planning.md](planning.md). Unit tests reached every branch using known scores; live Groq runs also reached all three labels across the supplied samples and the disclosed synthetic boundary probe.

## Appeals

I preserve the classification when an appeal is filed. The API validates the content UUID and reasoning, verifies that the content exists, inserts a linked appeal, changes the current status to `under_review`, and records an audit event. It returns a UUID and receipt confirmation. There is no automatic reversal and no claim that a human reviewer has acted.

The real integration test appealed content `f1d9c044-7b89-4278-a817-d40b46138442` and received appeal `d6837ac3-618a-4953-a7de-f80d06f48b6b`. Its original attribution remained `uncertain`, and its current status became `under_review`. The test reasoning explicitly identifies itself as synthetic; it is not a fabricated claim of an actual creator's work. A reviewer could inspect the original text, scores, timestamp, label, current status, and linked reasoning through `/log`.

## Rate Limiting

I configured Flask-Limiter with **`10 per minute;100 per day`** and **`storage_uri="memory://"`**. Text and metadata share the same submission budget per client IP, preventing the metadata route from becoming a bypass. Other routes do not consume this budget. The limit supports normal local use while slowing repeated submissions. I use the actual remote address rather than trusting an arbitrary forwarded-IP header.

Offline tests observed 10 successful submissions followed by HTTP 429. The live run made seven valid submissions across both types, then observed **[400, 400, 400, 429]** while sending malformed submission probes. Invalid attempts consume the budget too; these probes did not waste extra Groq calls. `/log` remained available after the submission limit was reached. The minute limit was exercised live; the 100/day setting is configured, not claimed as a separately exhausted live quota. [Actual HTTP evidence](evidence/live_validation.json).

In-memory limits reset on restart and are not shared across workers. I would need a persistent backend and authenticated access for a multi-user deployment. [Flask-Limiter configuration](https://flask-limiter.readthedocs.io/en/stable/configuration.html).

## Audit Log

I store submissions, original decision JSON, signal details, appeals, certificates, content types, and timestamps in SQLite. `/log` returns structured events. A classification event keeps `status: classified` as its historical snapshot; `current_status` reflects a later appeal. The appeal event links back to the same content UUID.

These three entries are a field-selected view of actual `/log` output, not manually created events. The complete eight-event response, including full text and detector metrics, is preserved in [live_validation.json](evidence/live_validation.json). All content, appeals, and certificate requests in that evidence are programmatic test fixtures, not real human review activity.

```json
[
  {
    "event_id": "b4655a6b-8fc4-49f3-9594-20e63b3b5367",
    "event_type": "classification",
    "timestamp": "2026-10-12T20:36:42.756+00:00",
    "content_id": "fdbf27de-b793-479e-bee0-89b7e6b6700e",
    "creator_id": "probe-2",
    "content_type": "text",
    "attribution": "likely_human",
    "confidence": 0.7341964042814311,
    "ai_likelihood": 0.13290179785928447,
    "llm_score": 0.15,
    "structural_score": 0.1930059928642816,
    "lexical_score": 0.0,
    "label": "This content is likely human-written. Multiple signals indicate strong evidence of human authorship, although automated detection cannot prove authorship with certainty.",
    "status": "classified",
    "current_status": "classified"
  },
  {
    "event_id": "e5b6cc86-9433-4958-9f2c-e66ab5dfd67e",
    "event_type": "classification",
    "timestamp": "2026-10-12T20:36:46.313+00:00",
    "content_id": "f1d9c044-7b89-4278-a817-d40b46138442",
    "creator_id": "probe-3",
    "content_type": "text",
    "attribution": "uncertain",
    "confidence": 0.020953488372092988,
    "ai_likelihood": 0.4895232558139535,
    "llm_score": 0.65,
    "structural_score": 0.5484108527131782,
    "lexical_score": 0.0,
    "label": "We could not confidently determine whether this content was written by a human or generated by AI. This result should not be treated as proof of authorship.",
    "status": "classified",
    "current_status": "under_review"
  },
  {
    "event_id": "34866c0d-4303-46a7-805b-5168f4db8bb1",
    "event_type": "appeal",
    "timestamp": "2026-10-12T20:36:53.303+00:00",
    "content_id": "f1d9c044-7b89-4278-a817-d40b46138442",
    "creator_id": "probe-3",
    "content_type": "text",
    "status": "under_review",
    "current_status": "under_review",
    "appeal_id": "d6837ac3-618a-4953-a7de-f80d06f48b6b",
    "creator_reasoning": "Synthetic API test: I request review of this formal style probe; this statement is not evidence of its real authorship.",
    "original_attribution": "uncertain",
    "original_confidence": 0.020953488372092988
  }
]
```

## Stretch Features

### Ensemble Detection

I implemented semantic, structural, and lexical signals with separate measurements, visible outputs, and 50/30/20 weights. The weighted average resolves conflicting style evidence without pretending that agreement proves origin. The short-input and failed-semantic guards preserve uncertainty.

### Provenance Certificate

`POST /verify-human` requires a creator identifier, the literal JSON boolean `authorship_attestation: true`, and a creation-process description of at least 20 characters. It stores a unique certificate with `verification_status: self_attested`. Subsequent submissions carry a separate `verified_human_credential` object, including the display label **Verified-human credential — self-attested prototype**. It does not change the detector scores or override the transparency label.

The programmatic test created certificate `74f31e94-88c2-43e5-8958-c481e72fc18a` and verified that a later submission carried the same ID. This validates the workflow, not a real person's identity. Creator IDs are unauthenticated strings in this local prototype, and anyone can make an attestation. The credential is not cryptographic proof, independent human verification, or a guarantee of authorship.

### Analytics Dashboard

`GET /analytics` returns original attribution counts, the fraction of distinct submissions appealed, and average confidence. Repeated appeals count separately as events but do not inflate the distinct-submission appeal rate. `/dashboard` renders those metrics as simple HTML.

The actual live run contained **7 submissions**, **1 appeal**, an appeal rate of **0.1429**, and average confidence **0.4592**. Content-type counts were {'text': 6, 'metadata': 1}. The dashboard returned HTTP 200 and rendered all three required measures. Its scope is local analytics; it is not a public hosted application.

### Second Content Type: Structured Metadata

I accept a structured object with title, description, tags, and process notes. I retain the fields in SQLite and pass a typed JSON object to the LLM with metadata-specific instructions. Structural scoring processes the three prose fields separately, then weights them by token count. Lexical scoring combines **70% field-weighted prose score, 20% description/process vocabulary overlap, and 10% tag redundancy**. Field coverage and per-field metrics are exposed. Tags are not treated as ordinary prose sentences.

The live metadata fixture returned content type `metadata`, AI likelihood **0.3229**, confidence **0.3542**, and attribution `uncertain`. Its field-aware metrics were checked in the HTTP response and storage. The fictional garden-map creation story is explicitly synthetic test data. This endpoint estimates the style of the metadata, not the actual provenance of an underlying image, document, or other asset.

## Validation

I required two separate test layers. The offline command ran **53 tests: 53 passed, 0 failed, 0 skipped**. Groq was mocked, databases were temporary, and known-value tests checked weighting, boundary labels, confidence, transactions, repeated appeals, rate limiting, and metadata handling. [Recorded test result](evidence/unit_tests.json).

Codex ran the actual commands and HTTP calls under my instructions. The live workflow used the real `openai/gpt-oss-120b` model and checked every requested endpoint. The four supplied samples differed by **0.4385** in AI likelihood and **0.7132** in confidence. The formal sample stayed uncertain, while the edited-AI-style sample leaned toward human without crossing the conservative human threshold. The first generic AI-like sample also stayed uncertain; I did not relabel it or lower thresholds to force agreement with its name.

The first repetitive synthetic sample scored 0.8363 and remained uncertain. I then added a disclosed uniform synthetic diagnostic to verify that the high-AI branch could be reached with the thresholds unchanged. It scored 0.9205 and reached likely_ai. This is coverage testing, not independent evidence of accuracy. [Additional boundary result](evidence/ai_boundary_validation.json).

I also tested the actual `python app.py` entry point after finding port 5000 occupied. Port 5050 served health and dashboard requests successfully, and the process stopped cleanly. Both live validation servers also shut down. [Entry-point evidence](evidence/entrypoint_validation.json), [observed changes](evidence/validation_changes.json).

My initial plan and stretch plan preceded application files. [The local planning sequence](evidence/planning_sequence.json) records timestamps and hashes without claiming Git-history proof.

## Known Limitations

- Formal academic or non-native English can look uniform and conventional across all signals. The uncertain result for the formal probe is useful, but one example does not establish fairness.
- Poetry, templates, and specialized terminology may score highly on lexical repetition. The deliberately repetitive boundary diagnostic shows how easily synthetic regularity can produce a strong result.
- Edited AI prose can look situated and personal. The edited-AI-style probe's low semantic score illustrates a possible false-negative risk; its actual authorship was not independently established.
- Short text has unstable variance and diversity measurements. I shrink the heuristics and force uncertain below 20 prose tokens, but sentence splitting and tokenization remain approximate and mainly intended for English prose.
- The likelihood, weights, and confidence are heuristic and uncalibrated. I do not report accuracy, false-positive rates, or statistical significance from these style probes.
- The fixed prompt treats content as data, but prompt injection may still bias an LLM. API failures are visible neutral evidence, not inferred authorship.
- Certificates and process notes are self-reported. There is no login, ownership enforcement for appeals, or independent identity verification. `/log` exposes submitted text locally, and semantic requests send that text to Groq. I keep the server bound to loopback and would add authentication, authorization, retention controls, and persistent rate limits before broader deployment.
- The SQLite administrator can change the database; this is not a cryptographically signed provenance chain. The application preserves original decisions, but no tamper-proof claim is made.

## Spec Reflection

The spec helped me keep likelihood separate from confidence and made appeals a state transition rather than an overwritten verdict. Its exact label text and required audit fields gave me testable contracts. The fixed weights and conservative AI threshold also prevented me from adjusting the detector merely to make the supplied examples look successful.

Testing the local run command exposed one necessary change: port 5000 was already occupied. Under my testing instructions, Codex replaced the fixed port with configurable `PORT`, default 5050, and verified the entry point again. I kept the scoring rules unchanged while adding the separate synthetic probe to cover likely_ai. The model replacement is a separate divergence from the original course handout.

## AI Usage

I directed the architecture and supplied the weights, thresholds, confidence formula, exact labels, storage choice, endpoint requirements, and no-commit constraint. I used Codex to implement and test that design. The saved results document Codex's automated checks.

First, I supplied the M3/M4 detector and scoring requirements. Codex produced the Flask skeleton, Groq JSON parser, and deterministic signals. I constrained the implementation to the specified 50/30/20 formula and 0.85/0.20 thresholds, required neutral failure handling, and required known-answer tests rather than accepting plausible-looking outputs. These constraints came from my project brief; Codex implemented the functions and ran the automated checks.

Second, I supplied the M5 appeals, storage, rate-limit, and testing requirements. Codex produced the transactional SQLite flow and test suite. I required preservation of original classifications, real observed HTTP 429 responses, and separate live evidence. Testing exposed the occupied default port, and the implementation was corrected and retested as documented above. The extra synthetic probe addressed a coverage gap without weakening the threshold. Codex made and retested these changes under my testing instructions.

Third, Codex ran a documentation review before the first commit, and I approved that pre-commit review before the repository history was created. It corrected three overstatements in the draft wording: the discourse-marker list is now described as disclosed in source rather than externally validated, preserved decisions are no longer implied to be tamper-resistant, and automated checks are distinguished from personal review. The design did not change. [The planning sequence](evidence/planning_sequence.json) records these corrections with the earlier timestamps and hashes preserved.

Fourth, I had Claude (Anthropic) audit the finished project before submission:
- It confirmed that `config.py`, `scoring.py`, the tests and this README use the same weights, thresholds and rate limit.
- It reran the 53 offline tests, all passing.
- It exercised every endpoint over local HTTP on 2026-11-27 with the Groq key blanked, so no external call could be made:
  - malformed or missing input returned 400;
  - a failed semantic signal and text under 20 tokens were both forced to `uncertain`, with the reasons listed;
  - an appeal moved the item to `under_review` and kept the original attribution, and an unknown `content_id` returned 404;
  - `/log`, `/analytics` (7 metrics) and `/dashboard` responded;
  - the certificate came back `self_attested` with its limitation stated;
  - the 11th submission inside a minute returned 429 with `Retry-After: 60`.

The live Groq results above come from the earlier 2026-10-12 run; this audit made no new model calls.

The synthetic examples and metadata stories are test fixtures. Attestation and appeal API calls are automated exercises, not fabricated human verification or review. I have kept the model prompt and actual outputs so the assistance and its limits are inspectable.

## Portfolio Walkthrough

[Watch the Provenance Guard walkthrough (2:59)](https://drive.google.com/file/d/1y7A5uOX8yWkKzCZw47FZxtQH3DLc4rdj/view?usp=drivesdk)

I recorded this walkthrough with semantic detection deliberately offline. The health endpoint returned `ok`, listed `openai/gpt-oss-120b` as the configured model and showed `semantic_configured: false`. I submitted text and inspected the structural and lexical scores. With the semantic signal at its neutral value, the API returned an AI likelihood of 0.3856, confidence of 0.2288 and an `uncertain` label.

I appealed that decision and saw `under_review` alongside the original classification. I then triggered HTTP 429 and opened the dashboard. It showed one submission, one appeal, a 100% appeal rate and average confidence of 0.229. The earlier [live Groq run](evidence/live_validation.json) records the semantic signal with the provider available.

## Repository Files and Security

| Files | Purpose |
|---|---|
| `app.py`, `config.py` | Flask factory, validation, routes, runtime settings, and rate limit. |
| `detectors.py`, `scoring.py`, `labels.py` | Three signals, exact ensemble arithmetic, and transparency text. |
| `storage.py` | SQLite schema, original decisions, appeals, credentials, events, and analytics. |
| `templates/dashboard.html` | Local analytics interface. |
| `prompts/semantic.txt` | Exact reproducible semantic prompt. |
| `tests/` | Offline tests and disclosed validation fixtures. |
| `scripts/` | Repeatable live validation, test-result recording, and security checks. |
| `evidence/` | Actual live responses, tests, planning sequence, corrections, and security check. |
| `planning.md`, `requirements*.txt`, `.env.example` | Design, setup, and dependency configuration. |

I ignore `.env`, virtual environments, runtime databases, logs, and bytecode. The local key is stored with owner-only file permissions and never printed. The security check scans files intended for version control, including untracked files, and checks local documentation links.
