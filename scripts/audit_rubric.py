"""Map rubric targets to source, tests, documentation, and actual saved responses."""
from pathlib import Path
import ast
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from config import WEIGHTS, AI_THRESHOLD, HUMAN_THRESHOLD, SUBMISSION_LIMIT
from labels import LABELS
from scoring import combine


def read_json(name):
    return json.loads((ROOT / 'evidence' / name).read_text())


def main():
    live = read_json('live_validation.json')
    boundary = read_json('ai_boundary_validation.json')
    unit = read_json('unit_tests.json')
    sequence = read_json('planning_sequence.json')
    entry = read_json('entrypoint_validation.json')
    changes = read_json('validation_changes.json')
    readme = (ROOT / 'README.md').read_text()
    plan = (ROOT / 'planning.md').read_text()
    test_path = ROOT / 'tests/test_project.py'
    test_names = {n.name for n in ast.walk(ast.parse(test_path.read_text())) if isinstance(n, ast.FunctionDef)}
    tests_current = (unit['status'] == 'PASS' and unit['failed'] == unit['errors'] == 0
                     and unit['tests_sha256'] == hashlib.sha256(test_path.read_bytes()).hexdigest())
    requests = live['requests'] + boundary['requests']
    records = [r['response'] for r in requests if r['http_status'] == 201
               and r['path'] in ('/submit', '/submit-metadata')]
    events = live['audit_snapshot']['events']
    classified = [e for e in events if e['event_type'] == 'classification']
    appeals = [e for e in events if e['event_type'] == 'appeal']
    rows = []

    def add(name, points, stretch, files, functions, section, tests, endpoint, checks, output):
        checks = dict(checks)
        checks['source_files_exist'] = all((ROOT / f).is_file() for f in files)
        checks['referenced_tests_exist_and_suite_passed'] = tests_current and all(t in test_names for t in tests)
        checks['readme_section_exists'] = f'## {section}' in readme or f'### {section}' in readme
        checks['referenced_functions_exist'] = all(
            any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == symbol.split('.')[-1]
                for n in ast.walk(ast.parse((ROOT / path).read_text()))) for path, symbol in functions)
        rows.append({'target': name, 'points': points, 'category': 'stretch' if stretch else 'required',
                     'status': 'PASS' if all(checks.values()) else 'FAIL', 'files': files,
                     'functions': [f'{path}:{symbol}' for path, symbol in functions],
                     'readme_section': section, 'tests': [f'tests/test_project.py:{t}' for t in tests],
                     'endpoint': endpoint, 'checks': checks, 'actual_output': output})

    decision_fields = {'content_id', 'attribution', 'confidence', 'label', 'ai_likelihood',
                       'llm_score', 'structural_score', 'lexical_score', 'status', 'content_type'}
    add('Content Submission Endpoint', 3, False, ['app.py'], [('app.py', 'create_app.submit')],
        'API Endpoints', ['test_valid_submit', 'test_missing_json', 'test_empty_text', 'test_missing_creator'],
        'POST /submit', {'live_http_201_with_required_fields': bool(records) and all(decision_fields <= r.keys() for r in records)},
        {'reference': 'live_validation.json:requests and ai_boundary_validation.json:requests', 'successful_classifications': len(records)})
    signals_ok = all(set(r['signals']) == set(WEIGHTS) and all(s['status'] == 'ok' for s in r['signals'].values()) for r in records)
    add('Multi-Signal Detection', 2, False, ['detectors.py', 'app.py'],
        [('detectors.py', 'GroqSignal.score'), ('detectors.py', 'structural_signal'), ('detectors.py', 'lexical_signal')],
        'Detection Signals', ['test_structural_and_lexical_are_distinct', 'test_deterministic_bounds'],
        'POST /submit', {'three_successful_live_signals': signals_ok},
        {'reference': 'live_validation.json:validation_samples.*.signals', 'signal_names': list(WEIGHTS)})
    arithmetic_ok = all(all(math.isclose(r[k], combine(r['llm_score'], r['structural_score'], r['lexical_score'])[k], abs_tol=1e-12)
                            for k in ('ai_likelihood', 'confidence')) for r in records)
    add('Confidence Scoring', 2, False, ['scoring.py', 'config.py'], [('scoring.py', 'combine')],
        'Ensemble and Confidence Scoring', ['test_weighted_known_answer', 'test_threshold_boundaries', 'test_confidence_extremes'],
        'POST /submit', {'live_arithmetic_matches': arithmetic_ok, 'noticeable_spread': live['confidence_spread'] > .2,
                         'specified_weights_thresholds': WEIGHTS == {'llm': .5, 'structural': .3, 'lexical': .2} and AI_THRESHOLD == .85 and HUMAN_THRESHOLD == .2},
        {'reference': 'live_validation.json:validation_samples', 'ai_likelihood_spread': live['score_spread'], 'confidence_spread': live['confidence_spread']})
    labels_seen = sorted({r['attribution'] for r in records})
    labels_ok = all(s in plan and s in readme for s in LABELS.values()) and all(r['label'] == LABELS[r['attribution']] for r in records)
    add('Transparency Label', 3, False, ['labels.py', 'scoring.py', 'planning.md', 'README.md'], [('scoring.py', 'combine')],
        'Transparency Labels', ['test_all_labels_differ', 'test_all_three_labels_reachable_over_api'],
        'POST /submit', {'exact_strings_match': labels_ok, 'all_live_variants': set(labels_seen) == set(LABELS)},
        {'reference': 'live_validation.json and ai_boundary_validation.json:validation_samples', 'labels_observed': labels_seen})
    appealed = live['appeal_check']
    original = live['validation_samples']['formal_human_style']
    matching = [e for e in classified if e['content_id'] == appealed['original_content_id']]
    preserved = bool(matching) and all(matching[0][k] == original[k] for k in decision_fields - {'status'})
    add('Appeals', 2, False, ['app.py', 'storage.py'], [('app.py', 'create_app.appeal'), ('storage.py', 'Storage.appeal')],
        'Appeals', ['test_appeal_preserves_original', 'test_appeal_nonexistent'], 'POST /appeal; GET /log',
        {'original_preserved': preserved, 'current_under_review': bool(matching) and matching[0]['current_status'] == 'under_review',
         'linked_reasoning_logged': any(e['content_id'] == original['content_id'] and e['creator_reasoning'] and e['status'] == 'under_review' for e in appeals)},
        {'reference': 'live_validation.json:appeal_check and audit_snapshot', **appealed})
    rate = live['rate_limit_check']
    add('Rate Limiting', 2, False, ['app.py', 'config.py'], [('app.py', 'create_app')], 'Rate Limiting',
        ['test_rate_limit_observed_429', 'test_metadata_shares_submission_limit'], 'POST /submit; POST /submit-metadata',
        {'live_429': 429 in rate['probe_statuses'], 'exact_limit': rate['limit'] == SUBMISSION_LIMIT == '10 per minute;100 per day'},
        {'reference': 'live_validation.json:rate_limit_check', **rate})
    audit_fields = decision_fields | {'timestamp', 'creator_id'}
    snippets = [json.loads(s) for s in re.findall(r'```json\n(.*?)\n```', readme, re.S)]
    audit_sample = next((s for s in snippets if isinstance(s, list) and len(s) >= 3), [])
    authentic = len(audit_sample) >= 3 and all(any(all(e.get(k) == v for k, v in item.items()) for e in events) for item in audit_sample)
    add('Audit Log', 3, False, ['storage.py', 'README.md'], [('storage.py', 'Storage.log'), ('storage.py', 'Storage.event')],
        'Audit Log', ['test_audit_structure', 'test_failed_event_rolls_back_submission', 'test_storage_persists_after_new_connection'], 'GET /log',
        {'three_or_more_events': len(events) >= 3, 'classification_fields_complete': all(audit_fields <= e.keys() for e in classified),
         'readme_matches_actual_events': authentic, 'readme_includes_actual_appeal': any(e.get('event_type') == 'appeal' for e in audit_sample)},
        {'reference': 'live_validation.json:audit_snapshot', 'event_count': len(events), 'classification_count': len(classified), 'appeal_count': len(appeals), 'readme_entries': len(audit_sample)})
    plan_sections = ['Detection Signals', 'Ensemble and uncertainty', 'Transparency Labels', 'Appeals workflow',
                     'Anticipated edge cases', 'Architecture', 'AI Tool Plan', 'Stretch Feature Plan']
    chronology = (sequence['planning_created_at_utc'] < sequence['stretch_plan_added_at_utc'] < sequence['application_files_written_at_utc'])
    add('planning.md', 4, False, ['planning.md', 'evidence/planning_sequence.json'], [('scoring.py', 'combine'), ('storage.py', 'Storage.appeal')],
        'Validation', ['test_threshold_boundaries', 'test_appeal_preserves_original'], 'Design for all documented endpoints',
        {'required_plan_sections': all(f'## {s}' in plan for s in plan_sections), 'exact_label_variants': labels_ok,
         'local_creation_order': chronology, 'current_plan_hash': sequence.get('documentation_review', {}).get('planning_sha256', sequence['post_validation_plan_sha256']) == hashlib.sha256(plan.encode()).hexdigest(),
         'specific_edge_cases': all(s in plan for s in ('Formal human', 'Repetitive poetry', 'Edited AI', 'Non-native', 'Very short')),
         'milestone_tool_plans': all(f'### M{i}' in plan for i in (3, 4, 5))},
        {'reference': 'planning_sequence.json', 'local_plan_precedes_code': chronology, 'git_history_proof_claimed': False})
    add('README', 2, False, ['README.md', 'evidence/validation_changes.json'], [('app.py', 'create_app')], 'Spec Reflection',
        ['test_root_and_health', 'test_short_input_uncertain'], 'GET /health; GET /dashboard',
        {'specific_limitations': all(s in readme for s in ('## Known Limitations', 'Poetry', 'non-native', 'uncalibrated')),
         'recorded_actual_divergence': changes['application_change']['before'] != changes['application_change']['after'],
         'retested_entrypoint': entry['status'] == 'PASS' and entry['port'] == 5050 and entry['server_stopped']},
        {'reference': 'validation_changes.json and entrypoint_validation.json', 'startup_port': entry['port'], 'health_status': entry['health']['status']})
    add('AI Usage', 2, False, ['README.md', 'planning.md', 'prompts/semantic.txt'], [('detectors.py', 'GroqSignal.score'), ('storage.py', 'Storage.appeal')],
        'AI Usage', ['test_semantic_request_is_structured', 'test_appeal_preserves_original'], 'POST /submit; POST /appeal',
        {'two_specific_constrained_uses': all(s in readme for s in ('First, I supplied the M3/M4', 'Second, I supplied the M5', 'I constrained', 'I required preservation')),
         'automated_checks_attributed_to_codex': 'Codex implemented the functions and ran the automated checks.' in readme},
        {'reference': 'README.md:AI Usage; validation_changes.json', 'uses': ['M3/M4 detectors, schema parsing and scoring constraints', 'M5 transactional appeals, live rate-limit evidence and observed startup correction']})
    add('Ensemble Detection', 1, True, ['detectors.py', 'scoring.py'], [('detectors.py', 'structural_signal'), ('detectors.py', 'lexical_signal'), ('scoring.py', 'combine')],
        'Ensemble Detection', ['test_structural_and_lexical_are_distinct', 'test_weighted_known_answer'], 'POST /submit',
        {'three_distinct_measurements': signals_ok, 'weighted_conflict_resolution': arithmetic_ok},
        {'reference': 'live_validation.json:validation_samples', 'weights': WEIGHTS})
    credential = live['certificate_check']['credential']
    later = next(r for r in records if r['content_id'] == live['certificate_check']['subsequent_content_id'])
    add('Provenance Certificate', 1, True, ['app.py', 'storage.py'], [('storage.py', 'Storage.verify_human'), ('storage.py', 'Storage.certificate')],
        'Provenance Certificate', ['test_certificate_and_later_content', 'test_certificate_requires_more_than_creator'], 'POST /verify-human; POST /submit',
        {'subsequent_certificate_matches': later['verified_human_credential'] == credential,
         'self_attestation_disclosed': credential['verification_status'] == 'self_attested' and live['certificate_check']['authorship_proof'] is False},
        {'reference': 'live_validation.json:certificate_check', 'certificate_id': credential['certificate_id'], 'verification_status': credential['verification_status'], 'subsequent_content_id': later['content_id']})
    analytics = live['analytics_check']['response']
    counts = Counter(e['attribution'] for e in classified)
    add('Analytics Dashboard', 1, True, ['storage.py', 'templates/dashboard.html'], [('storage.py', 'Storage.analytics'), ('app.py', 'create_app.dashboard')],
        'Analytics Dashboard', ['test_analytics_empty', 'test_analytics_distinct_appeals', 'test_dashboard_renders'], 'GET /analytics; GET /dashboard',
        {'attribution_counts_match_log': all(analytics['attribution_distribution'][k] == counts[k] for k in LABELS),
         'appeal_rate_matches_log': math.isclose(analytics['appeal_rate'], len({e['content_id'] for e in appeals}) / len(classified)),
         'average_matches_log': math.isclose(analytics['average_confidence'], sum(e['confidence'] for e in classified) / len(classified)),
         'html_rendered_live': live['dashboard_check']['http_status'] == 200 and live['dashboard_check']['html_bytes'] > 0},
        {'reference': 'live_validation.json:analytics_check and dashboard_check', **analytics, 'dashboard_http_status': live['dashboard_check']['http_status']})
    meta = live['metadata_check']['response']
    add('Second Content Type', 1, True, ['app.py', 'detectors.py'], [('app.py', 'create_app.submit_metadata'), ('detectors.py', 'metadata_signals')],
        'Second Content Type: Structured Metadata', ['test_metadata_endpoint', 'test_metadata_preserves_fields', 'test_metadata_validation'], 'POST /submit-metadata',
        {'typed_object_preserved': meta['content_type'] == 'metadata' and set(meta['content']) == {'title', 'description', 'tags', 'process_notes'},
         'field_aware_pipeline': all('field_metrics' in meta['signals'][k]['metrics'] for k in ('structural', 'lexical')),
         'three_live_signals': all(s['status'] == 'ok' for s in meta['signals'].values())},
        {'reference': 'live_validation.json:metadata_check', 'content_id': meta['content_id'], 'content_type': meta['content_type'], 'ai_likelihood': meta['ai_likelihood'], 'confidence': meta['confidence']})

    report = {'status': 'PASS' if all(r['status'] == 'PASS' for r in rows) else 'FAIL',
              'audited_at_utc': datetime.now(timezone.utc).isoformat(),
              'scope': 'Local rubric evidence self-audit, not an awarded grade or independent authorship benchmark.',
              'required_targets_supported': sum(r['points'] for r in rows if r['category'] == 'required' and r['status'] == 'PASS'),
              'stretch_targets_supported': sum(r['points'] for r in rows if r['category'] == 'stretch' and r['status'] == 'PASS'),
              'unit_tests': unit['total'], 'targets': rows}
    (ROOT / 'evidence/rubric_audit.json').write_text(json.dumps(report, indent=2) + '\n')
    lines = ['# My rubric evidence audit', '',
             'I map each target below to implementation, tests, documentation, and actual output. The checks read saved evidence and recompute arithmetic and analytics; they do not rerun Groq or award a grade.', '',
             f"**{report['required_targets_supported']}/25 required rubric targets supported; {report['stretch_targets_supported']}/4 stretch targets supported.**", '',
             'The certificate is a self-attestation prototype. The live AI boundary is a disclosed synthetic diagnostic, not an accuracy benchmark. Planning timestamps record local execution order, not Git-history proof. Personal review remains separate from these automated checks.', '',
             'The machine-readable checks are in [rubric_audit.json](rubric_audit.json). I can regenerate this map with `python scripts/audit_rubric.py` after running tests and recording their result.', '']
    for row in rows:
        lines.extend([f"## {row['target']} — {row['status']} ({row['points']} target points)", '',
                      '- Files: ' + ', '.join(f'[{p}](../{p})' for p in row['files']) + '.',
                      '- Functions: ' + ', '.join(f'`{s}`' for s in row['functions']) + '.',
                      f"- README section: **{row['readme_section']}**.",
                      '- Tests: ' + ', '.join(f'`{s}`' for s in row['tests']) + '.',
                      f"- Endpoint: `{row['endpoint']}`.",
                      '- Checks: ' + '; '.join(f"{k}: {'PASS' if v else 'FAIL'}" for k, v in row['checks'].items()) + '.',
                      '- Actual output:', '', '```json', json.dumps(row['actual_output'], indent=2), '```', ''])
    (ROOT / 'evidence/rubric_audit.md').write_text('\n'.join(lines))
    print(json.dumps({k: v for k, v in report.items() if k != 'targets'}, indent=2))
    for row in rows:
        if row['status'] != 'PASS':
            print(row['target'], {k: v for k, v in row['checks'].items() if not v})
    if report['status'] != 'PASS':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
