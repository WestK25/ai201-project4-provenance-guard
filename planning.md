# My Provenance Guard plan

## Goal and scope

I chose a local Flask prototype that estimates textual authorship patterns, explains uncertainty, and preserves decisions for appeal. My project brief fixes the three-signal architecture, conservative thresholds, confidence formula, SQLite storage, and required endpoints. I use AI as an implementation assistant within those constraints. Detection is not proof of authorship and is not suitable as the sole basis for an academic or disciplinary decision.

I will write this plan before implementation and add the dedicated stretch plan before implementing those features. All work in this pass stays local and uncommitted. Timestamps and hashes can document the sequence of files created during this session; they are not Git-history evidence.

## Detection Signals

### Signal 1 — LLM semantic/authorship signal

I will ask Groq's `openai/gpt-oss-120b` for a JSON AI-likelihood score from 0 to 1 and a brief explanation based on overall rhetorical/semantic patterns. I chose it to capture contextual cues that token counts miss, such as generic exposition versus situated, irregular personal narration. I will treat submitted content as untrusted data and request schema-constrained JSON. An explanation is an observation, not a claim that a model can know who wrote a passage. Formal human prose, editing, translation, and prompting can fool it. The score is not a calibrated probability. The model is configurable through `GROQ_MODEL`.

A missing key, API error, invalid JSON, nonfinite number, wrong type, or out-of-range score will produce a neutral 0.5 signal with an explicit failure status. I will preserve that failure in storage and force the overall attribution to uncertain when the semantic signal fails. I will not expose raw exception messages or credentials to clients.

### Signal 2 — Structural stylometry signal

I will use deterministic sentence and punctuation measurements: mean sentence length, population variance, coefficient of variation, comma/semicolon clause density, punctuation density, and length uniformity. I chose structure because repetitive sentence shapes and consistently long, polished sentences are observable independently of an LLM. The score will combine normalized uniformity, sustained sentence length, and clause regularity, with disclosed bounds and no learned coefficients.

This measures form, not vocabulary. Academic writing and formulaic reports may look AI-like; poetry and unusual punctuation can confuse sentence splitting. Fewer than three sentences will reduce the signal toward 0.5 because variance estimates are weak. Metrics and the amount of shrinkage will be exposed.

### Signal 3 — Lexical/repetition signal

I will separately measure token diversity, repeated word trigrams, and the density of a small list of generic discourse markers disclosed in the source code. I chose these lexical measurements because vocabulary reuse and repeated phrasing differ from sentence geometry. The detector will not use sentence lengths or punctuation in this score. Type-token ratio depends on text length, so I will disclose the token count and require sufficient tokens before giving this heuristic full weight.

Repetitive poetry, specialized vocabulary, and non-native English can trigger these patterns. A writer can evade them by editing, and a lack of familiar markers does not establish human authorship. These are transparent heuristics, not validated forensic statistics.

## Ensemble and uncertainty

My starting and intended weights are **LLM 50%, structural 30%, lexical 20%**:

`ai_likelihood = 0.50 * llm_score + 0.30 * structural_score + 0.20 * lexical_score`

`confidence = 2 * abs(ai_likelihood - 0.5)`

The confidence value measures distance from the uncertain midpoint. It is not an empirically calibrated chance of correctness. Conflicting signals pull the weighted score toward the middle; no signal is a veto except an explicit insufficient-evidence guard.

- `ai_likelihood >= 0.85` means `likely_ai`.
- `ai_likelihood <= 0.20` means `likely_human`.
- Otherwise attribution is `uncertain`.

I deliberately require a stronger AI score because falsely accusing a human creator is harmful. Text below 20 word tokens, unavailable/failed LLM evidence, or insufficient metadata will remain uncertain even if arithmetic crosses a threshold. I will still show the arithmetic scores and confidence, alongside the uncertainty reason. I will test exact threshold boundaries and keep plan, code, README, and tests consistent. I will change weights or formulas only after observing and recording a concrete problem, preserving before/after results.

## Transparency Labels

### High-confidence AI

This content is likely AI-generated. Multiple signals indicate strong AI involvement, but automated detection can be wrong. The creator may appeal this result.

### High-confidence human

This content is likely human-written. Multiple signals indicate strong evidence of human authorship, although automated detection cannot prove authorship with certainty.

### Uncertain

We could not confidently determine whether this content was written by a human or generated by AI. This result should not be treated as proof of authorship.

I will use these exact strings in the implementation and README and test all three classifications. Passing reachability tests is separate from proving detector accuracy on genuine authorship data.

## Appeals workflow

A creator submits `content_id` and `creator_reasoning` to `POST /appeal`. I will validate the fields and UUID, locate the existing content, and reject nonexistent IDs. In one SQLite transaction, I will preserve the original attribution, scores, label, and original classification event; store the linked appeal; change the current content status to `under_review`; and add an appeal audit event. The API will return an appeal ID and receipt confirmation. Repeat appeals may be logged without erasing earlier reasoning.

A hypothetical human reviewer would see the content, creator identifier, timestamp, original decision, each signal's metrics/failure state, certificate information, and every appeal explanation. I will not claim that a human review occurred or automatically reverse the original classification. Creator IDs are local prototype identifiers, not authenticated identities; deployment would require authentication and access control.

## Anticipated edge cases

| Case | Signal-specific risk | Planned response |
|---|---|---|
| Formal human academic prose | Long uniform sentences affect structure; conventional transitions affect lexical scoring; the LLM may overread polish. | Conservative AI threshold, full signal disclosure, and an appeal. |
| Repetitive poetry | Low diversity and repeated trigrams inflate lexical scoring; fragments distort sentence segmentation. | Document genre limitations and keep short samples uncertain. |
| Edited AI text | Personal anecdotes and varied structure may lower all three scores. | Explain that a human-like style is not proof of human origin. |
| Non-native English | Repeated constructions and formal transitions may inflate structure/lexical scores. | Avoid a disciplinary interpretation; retain reasoning and uncertainty. |
| Very short text | Sentence variance and diversity estimates are unstable. | Shrink heuristics toward neutral and force uncertain under 20 tokens. |
| Formulaic human reports | Reused templates can look uniform and generic to all three signals. | Treat agreement as fallible rather than as independent proof. |
| Prompt injection in content | Instructions embedded in a comment may bias the LLM. | Serialize it as data, use a fixed system prompt, validate output, and acknowledge residual risk. |
| Missing or misleading metadata | Omitted process fields remove context; self-reported notes may be false. | Validate structure, expose field coverage, and avoid treating notes as verified provenance. |

## Architecture

```mermaid
flowchart TD
    S[POST /submit: text + creator_id] --> V[Validate JSON and limits]
    V --> L[Groq semantic signal]
    V --> T[Structural stylometry]
    V --> X[Lexical and repetition signal]
    L --> E[Weighted ensemble]
    T --> E
    X --> E
    E --> C[AI likelihood + confidence + attribution]
    C --> B[Exact transparency label]
    B --> D[(SQLite submissions + preserved audit events)]
    D --> R[JSON response with scores and content_id]
    A[POST /appeal: content_id + creator_reasoning] --> F[Locate original content]
    F --> P[Preserve decision and capture reasoning]
    P --> U[Update current status to under_review]
    U --> D
    D --> Q[Appeal receipt]
```

I will keep detection/scoring independent of Flask routes and keep persistence in a small SQLite module. This supports deterministic unit tests and direct checks of transaction behavior. I will use parameterized SQL and foreign keys. The log will show preserved event snapshots plus current submission status, so an appeal does not silently rewrite the historical decision. Runtime databases and credentials will be ignored. Preserving decisions through the API does not make the SQLite file tamper-proof; someone with direct database access can still change it.

## API Surface

| Route | Purpose |
|---|---|
| `POST /submit` | Validate and classify text; return all signals and a UUID. |
| `POST /appeal` | Preserve the original decision and log creator reasoning with under_review status. |
| `GET /log` | Return structured classification and appeal events, optionally filtered by content_id. |
| `GET /analytics` | Attribution counts, appeal rate, and average confidence. |
| `GET /dashboard` | Simple server-rendered view of actual stored analytics. |
| `POST /verify-human` | Prototype attestation and creation-process credential. |
| `POST /submit-metadata` | Field-aware attribution of a structured metadata object. |
| `GET /health` and `/` | Health/status and navigation to the dashboard. |

## Validation and rate limiting

I will use Flask-Limiter with `storage_uri="memory://"` and a shared `10 per minute;100 per day` submission budget per client IP across text and metadata. This permits ordinary local use while slowing automated submissions; sharing the budget prevents bypass through the second type. Other routes will not consume this budget. In-memory limits reset when the process restarts and do not coordinate multiple workers. I will use the actual remote address, not trust an arbitrary forwarded-IP header.

I will use Python unittest with Groq mocked, temporary SQLite databases, known arithmetic answers, invalid inputs, threshold boundaries, all label variants, transaction persistence, certificate linkage, analytics, metadata, and actual HTTP 429 responses. Unit tests will run without the internet. I will separately start a real local server and exercise live Groq, appeals, logs, rate limits, credentials, analytics, the dashboard, and metadata. I will preserve actual IDs and responses, distinguishing mocked tests from live results.

The four supplied prose examples are style probes, not independently verified human/AI ground truth. I will inspect their individual scores, combined scores, confidence, and labels. I expect clearly different scores, especially between formal generic prose and casual narration. I will report borderline false-positive risks even when the system produces an uncertain label. Any additional validation text I generate will be disclosed as synthetic. I will not tune until every supplied example matches its descriptive name.

## AI Tool Plan

### M3

I supplied the workspace constraints, Flask/API requirements, three-signal architecture, and semantic-signal failure policy to AI. I will use it to draft the Flask skeleton and first Groq detector. I constrained the model to gpt-oss-120b and required schema validation. Independent checks will include mocked API failures and real HTTP calls; automated checks performed by Codex will be identified as such.

### M4

I supplied the detector, ensemble, and uncertainty sections, including the 50/30/20 weights, distance-from-midpoint formula, and 0.85/0.20 thresholds. I will use AI for deterministic signal implementation and unit-test drafting. I will verify known arithmetic cases and boundary conditions and compare the four real validation responses. I will retain actual before/after evidence if tests lead to a revision.

### M5

I supplied the exact labels, appeals transaction, SQLite schema needs, and Flask-Limiter configuration. I will use AI to connect these components and build repeatable testing scripts. I require preserved original decisions, linked appeal records, observed 429 behavior, and no raw exceptions or keys in responses. I will distinguish automated checks from my later personal code review.

## Stretch Feature Plan

I am adding this section before writing implementation files.

### Ensemble detection

I will implement all three distinct signals as planned: semantic judgment, sentence/punctuation geometry, and lexical diversity/repetition. I will expose each score and its metrics, use the 50/30/20 weighted combination, and disclose that the signals can be correlated. Agreement is evidence of shared stylistic cues, not three independent proofs.

### Provenance certificate

`POST /verify-human` will require a creator identifier, an explicit boolean authorship attestation, and a creation-process description of at least 20 characters. It will produce a unique certificate ID and record `self_attested` verification status and an issue timestamp. Later submissions will display a separate `verified_human_credential` object describing the attestation, while leaving the detector's scores, attribution, and transparency label unchanged. I will call this a prototype verified-human credential based on self-attestation, not authenticated identity, cryptographic proof, or a human review. The same creator identifier will retrieve the existing credential on repeat verification.

### Analytics dashboard

I will calculate attribution counts, the proportion of distinct submissions appealed, and average confidence from SQLite. I will also expose total appeals and content-type counts so repeat appeals are not mistaken for distinct appealed posts. A small server-rendered `/dashboard` will show those figures and keep unsafe text escaped. Analytics will include both content types and all original attributions, including content under review.

### Structured metadata

`POST /submit-metadata` will validate `creator_id`, `title`, `description`, a list of distinct nonempty `tags`, and `process_notes`. I will retain these named fields as structured data, not concatenate them and pretend they are an ordinary post. Groq will receive a typed JSON object and a metadata-specific rubric. Structural scoring will measure prose fields separately and combine them by token count; lexical scoring will measure field vocabulary overlap, tag redundancy with title/description, and prose diversity/repetition. The result will expose field coverage and separate metrics. Self-reported process notes are unverified evidence about description style, not proof that the underlying asset was human-made. Metadata with fewer than 20 prose tokens will remain uncertain.

## Validation updates

The first live workflow produced distinct scores and passed the endpoint checks. Its labels were likely_human and uncertain; the first repetitive synthetic AI probe scored 0.8363, below 0.85. I retained the conservative threshold and added a separately disclosed uniform synthetic boundary probe, which reached likely_ai at 0.9205. This is reachability evidence, not an accuracy benchmark or a reason to revise the four supplied samples.

The local port check found 5000 occupied (errno 48), while 5050 was available. I changed the application entry point from fixed port 5000 to the configurable PORT value, default 5050, without stopping the other service. The actual observations and changes are recorded in evidence/validation_changes.json. I did not change the detector weights, confidence formula, or thresholds.
