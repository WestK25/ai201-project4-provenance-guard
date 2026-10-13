# My rubric evidence audit

I map each target below to implementation, tests, documentation, and actual output. The checks read saved evidence and recompute arithmetic and analytics; they do not rerun Groq or award a grade.

**25/25 required rubric targets supported; 4/4 stretch targets supported.**

The certificate is a self-attestation prototype. The live AI boundary is a disclosed synthetic diagnostic, not an accuracy benchmark. Planning timestamps record local execution order, not Git-history proof. Personal review remains separate from these automated checks.

The machine-readable checks are in [rubric_audit.json](rubric_audit.json). I can regenerate this map with `python scripts/audit_rubric.py` after running tests and recording their result.

## Content Submission Endpoint — PASS (3 target points)

- Files: [app.py](../app.py).
- Functions: `app.py:create_app.submit`.
- README section: **API Endpoints**.
- Tests: `tests/test_project.py:test_valid_submit`, `tests/test_project.py:test_missing_json`, `tests/test_project.py:test_empty_text`, `tests/test_project.py:test_missing_creator`.
- Endpoint: `POST /submit`.
- Checks: live_http_201_with_required_fields: PASS; source_files_exist: PASS; referenced_tests_exist_and_suite_passed: PASS; readme_section_exists: PASS; referenced_functions_exist: PASS.
- Actual output:

```json
{
  "reference": "live_validation.json:requests and ai_boundary_validation.json:requests",
  "successful_classifications": 8
}
```

## Multi-Signal Detection — PASS (2 target points)

- Files: [detectors.py](../detectors.py), [app.py](../app.py).
- Functions: `detectors.py:GroqSignal.score`, `detectors.py:structural_signal`, `detectors.py:lexical_signal`.
- README section: **Detection Signals**.
- Tests: `tests/test_project.py:test_structural_and_lexical_are_distinct`, `tests/test_project.py:test_deterministic_bounds`.
- Endpoint: `POST /submit`.
- Checks: three_successful_live_signals: PASS; source_files_exist: PASS; referenced_tests_exist_and_suite_passed: PASS; readme_section_exists: PASS; referenced_functions_exist: PASS.
- Actual output:

```json
{
  "reference": "live_validation.json:validation_samples.*.signals",
  "signal_names": [
    "llm",
    "structural",
    "lexical"
  ]
}
```

## Confidence Scoring — PASS (2 target points)

- Files: [scoring.py](../scoring.py), [config.py](../config.py).
- Functions: `scoring.py:combine`.
- README section: **Ensemble and Confidence Scoring**.
- Tests: `tests/test_project.py:test_weighted_known_answer`, `tests/test_project.py:test_threshold_boundaries`, `tests/test_project.py:test_confidence_extremes`.
- Endpoint: `POST /submit`.
- Checks: live_arithmetic_matches: PASS; noticeable_spread: PASS; specified_weights_thresholds: PASS; source_files_exist: PASS; referenced_tests_exist_and_suite_passed: PASS; readme_section_exists: PASS; referenced_functions_exist: PASS.
- Actual output:

```json
{
  "reference": "live_validation.json:validation_samples",
  "ai_likelihood_spread": 0.4384811682876628,
  "confidence_spread": 0.7132429159093381
}
```

## Transparency Label — PASS (3 target points)

- Files: [labels.py](../labels.py), [scoring.py](../scoring.py), [planning.md](../planning.md), [README.md](../README.md).
- Functions: `scoring.py:combine`.
- README section: **Transparency Labels**.
- Tests: `tests/test_project.py:test_all_labels_differ`, `tests/test_project.py:test_all_three_labels_reachable_over_api`.
- Endpoint: `POST /submit`.
- Checks: exact_strings_match: PASS; all_live_variants: PASS; source_files_exist: PASS; referenced_tests_exist_and_suite_passed: PASS; readme_section_exists: PASS; referenced_functions_exist: PASS.
- Actual output:

```json
{
  "reference": "live_validation.json and ai_boundary_validation.json:validation_samples",
  "labels_observed": [
    "likely_ai",
    "likely_human",
    "uncertain"
  ]
}
```

## Appeals — PASS (2 target points)

- Files: [app.py](../app.py), [storage.py](../storage.py).
- Functions: `app.py:create_app.appeal`, `storage.py:Storage.appeal`.
- README section: **Appeals**.
- Tests: `tests/test_project.py:test_appeal_preserves_original`, `tests/test_project.py:test_appeal_nonexistent`.
- Endpoint: `POST /appeal; GET /log`.
- Checks: original_preserved: PASS; current_under_review: PASS; linked_reasoning_logged: PASS; source_files_exist: PASS; referenced_tests_exist_and_suite_passed: PASS; readme_section_exists: PASS; referenced_functions_exist: PASS.
- Actual output:

```json
{
  "reference": "live_validation.json:appeal_check and audit_snapshot",
  "status": "PASS",
  "original_content_id": "f1d9c044-7b89-4278-a817-d40b46138442",
  "appeal_id": "d6837ac3-618a-4953-a7de-f80d06f48b6b",
  "original_decision_preserved": true,
  "current_status": "under_review"
}
```

## Rate Limiting — PASS (2 target points)

- Files: [app.py](../app.py), [config.py](../config.py).
- Functions: `app.py:create_app`.
- README section: **Rate Limiting**.
- Tests: `tests/test_project.py:test_rate_limit_observed_429`, `tests/test_project.py:test_metadata_shares_submission_limit`.
- Endpoint: `POST /submit; POST /submit-metadata`.
- Checks: live_429: PASS; exact_limit: PASS; source_files_exist: PASS; referenced_tests_exist_and_suite_passed: PASS; readme_section_exists: PASS; referenced_functions_exist: PASS.
- Actual output:

```json
{
  "reference": "live_validation.json:rate_limit_check",
  "status": "PASS",
  "limit": "10 per minute;100 per day",
  "successful_submissions_before_probe": 7,
  "probe_statuses": [
    400,
    400,
    400,
    429
  ],
  "note": "Malformed submissions also consume the shared IP budget; these rate-limit probes did not call Groq."
}
```

## Audit Log — PASS (3 target points)

- Files: [storage.py](../storage.py), [README.md](../README.md).
- Functions: `storage.py:Storage.log`, `storage.py:Storage.event`.
- README section: **Audit Log**.
- Tests: `tests/test_project.py:test_audit_structure`, `tests/test_project.py:test_failed_event_rolls_back_submission`, `tests/test_project.py:test_storage_persists_after_new_connection`.
- Endpoint: `GET /log`.
- Checks: three_or_more_events: PASS; classification_fields_complete: PASS; readme_matches_actual_events: PASS; readme_includes_actual_appeal: PASS; source_files_exist: PASS; referenced_tests_exist_and_suite_passed: PASS; readme_section_exists: PASS; referenced_functions_exist: PASS.
- Actual output:

```json
{
  "reference": "live_validation.json:audit_snapshot",
  "event_count": 8,
  "classification_count": 7,
  "appeal_count": 1,
  "readme_entries": 3
}
```

## planning.md — PASS (4 target points)

- Files: [planning.md](../planning.md), [evidence/planning_sequence.json](../evidence/planning_sequence.json).
- Functions: `scoring.py:combine`, `storage.py:Storage.appeal`.
- README section: **Validation**.
- Tests: `tests/test_project.py:test_threshold_boundaries`, `tests/test_project.py:test_appeal_preserves_original`.
- Endpoint: `Design for all documented endpoints`.
- Checks: required_plan_sections: PASS; exact_label_variants: PASS; local_creation_order: PASS; current_plan_hash: PASS; specific_edge_cases: PASS; milestone_tool_plans: PASS; source_files_exist: PASS; referenced_tests_exist_and_suite_passed: PASS; readme_section_exists: PASS; referenced_functions_exist: PASS.
- Actual output:

```json
{
  "reference": "planning_sequence.json",
  "local_plan_precedes_code": true,
  "git_history_proof_claimed": false
}
```

## README — PASS (2 target points)

- Files: [README.md](../README.md), [evidence/validation_changes.json](../evidence/validation_changes.json).
- Functions: `app.py:create_app`.
- README section: **Spec Reflection**.
- Tests: `tests/test_project.py:test_root_and_health`, `tests/test_project.py:test_short_input_uncertain`.
- Endpoint: `GET /health; GET /dashboard`.
- Checks: specific_limitations: PASS; recorded_actual_divergence: PASS; retested_entrypoint: PASS; source_files_exist: PASS; referenced_tests_exist_and_suite_passed: PASS; readme_section_exists: PASS; referenced_functions_exist: PASS.
- Actual output:

```json
{
  "reference": "validation_changes.json and entrypoint_validation.json",
  "startup_port": 5050,
  "health_status": "ok"
}
```

## AI Usage — PASS (2 target points)

- Files: [README.md](../README.md), [planning.md](../planning.md), [prompts/semantic.txt](../prompts/semantic.txt).
- Functions: `detectors.py:GroqSignal.score`, `storage.py:Storage.appeal`.
- README section: **AI Usage**.
- Tests: `tests/test_project.py:test_semantic_request_is_structured`, `tests/test_project.py:test_appeal_preserves_original`.
- Endpoint: `POST /submit; POST /appeal`.
- Checks: two_specific_constrained_uses: PASS; automated_checks_attributed_to_codex: PASS; source_files_exist: PASS; referenced_tests_exist_and_suite_passed: PASS; readme_section_exists: PASS; referenced_functions_exist: PASS.
- Actual output:

```json
{
  "reference": "README.md:AI Usage; validation_changes.json",
  "uses": [
    "M3/M4 detectors, schema parsing and scoring constraints",
    "M5 transactional appeals, live rate-limit evidence and observed startup correction"
  ]
}
```

## Ensemble Detection — PASS (1 target points)

- Files: [detectors.py](../detectors.py), [scoring.py](../scoring.py).
- Functions: `detectors.py:structural_signal`, `detectors.py:lexical_signal`, `scoring.py:combine`.
- README section: **Ensemble Detection**.
- Tests: `tests/test_project.py:test_structural_and_lexical_are_distinct`, `tests/test_project.py:test_weighted_known_answer`.
- Endpoint: `POST /submit`.
- Checks: three_distinct_measurements: PASS; weighted_conflict_resolution: PASS; source_files_exist: PASS; referenced_tests_exist_and_suite_passed: PASS; readme_section_exists: PASS; referenced_functions_exist: PASS.
- Actual output:

```json
{
  "reference": "live_validation.json:validation_samples",
  "weights": {
    "llm": 0.5,
    "structural": 0.3,
    "lexical": 0.2
  }
}
```

## Provenance Certificate — PASS (1 target points)

- Files: [app.py](../app.py), [storage.py](../storage.py).
- Functions: `storage.py:Storage.verify_human`, `storage.py:Storage.certificate`.
- README section: **Provenance Certificate**.
- Tests: `tests/test_project.py:test_certificate_and_later_content`, `tests/test_project.py:test_certificate_requires_more_than_creator`.
- Endpoint: `POST /verify-human; POST /submit`.
- Checks: subsequent_certificate_matches: PASS; self_attestation_disclosed: PASS; source_files_exist: PASS; referenced_tests_exist_and_suite_passed: PASS; readme_section_exists: PASS; referenced_functions_exist: PASS.
- Actual output:

```json
{
  "reference": "live_validation.json:certificate_check",
  "certificate_id": "74f31e94-88c2-43e5-8958-c481e72fc18a",
  "verification_status": "self_attested",
  "subsequent_content_id": "c98f11a8-fa86-40cc-87c3-8eefe16b855e"
}
```

## Analytics Dashboard — PASS (1 target points)

- Files: [storage.py](../storage.py), [templates/dashboard.html](../templates/dashboard.html).
- Functions: `storage.py:Storage.analytics`, `app.py:create_app.dashboard`.
- README section: **Analytics Dashboard**.
- Tests: `tests/test_project.py:test_analytics_empty`, `tests/test_project.py:test_analytics_distinct_appeals`, `tests/test_project.py:test_dashboard_renders`.
- Endpoint: `GET /analytics; GET /dashboard`.
- Checks: attribution_counts_match_log: PASS; appeal_rate_matches_log: PASS; average_matches_log: PASS; html_rendered_live: PASS; source_files_exist: PASS; referenced_tests_exist_and_suite_passed: PASS; readme_section_exists: PASS; referenced_functions_exist: PASS.
- Actual output:

```json
{
  "reference": "live_validation.json:analytics_check and dashboard_check",
  "total_submissions": 7,
  "attribution_distribution": {
    "likely_ai": 0,
    "likely_human": 2,
    "uncertain": 5
  },
  "appeal_rate": 0.14285714285714285,
  "total_appeals": 1,
  "appealed_submissions": 1,
  "average_confidence": 0.4591721759887823,
  "content_type_distribution": {
    "text": 6,
    "metadata": 1
  },
  "dashboard_http_status": 200
}
```

## Second Content Type — PASS (1 target points)

- Files: [app.py](../app.py), [detectors.py](../detectors.py).
- Functions: `app.py:create_app.submit_metadata`, `detectors.py:metadata_signals`.
- README section: **Second Content Type: Structured Metadata**.
- Tests: `tests/test_project.py:test_metadata_endpoint`, `tests/test_project.py:test_metadata_preserves_fields`, `tests/test_project.py:test_metadata_validation`.
- Endpoint: `POST /submit-metadata`.
- Checks: typed_object_preserved: PASS; field_aware_pipeline: PASS; three_live_signals: PASS; source_files_exist: PASS; referenced_tests_exist_and_suite_passed: PASS; readme_section_exists: PASS; referenced_functions_exist: PASS.
- Actual output:

```json
{
  "reference": "live_validation.json:metadata_check",
  "content_id": "e6e6c459-f748-47fb-898d-693197cd575b",
  "content_type": "metadata",
  "ai_likelihood": 0.3229198717948718,
  "confidence": 0.3541602564102564
}
```
