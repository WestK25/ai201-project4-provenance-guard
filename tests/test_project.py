"""Offline tests: Groq is always mocked or absent, never called over the network."""
import json
import math
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4
import httpx
from groq import APIConnectionError
from app import create_app
from config import AI_THRESHOLD, HUMAN_THRESHOLD, WEIGHTS, SUBMISSION_LIMIT
from detectors import GroqSignal, parse_llm, structural_signal, lexical_signal, metadata_signals, words
from labels import LABELS
from scoring import combine
from storage import Storage

ROOT=Path(__file__).resolve().parents[1]
SAMPLES=json.loads((ROOT/'tests/validation_inputs.json').read_text())['samples']
METADATA={'title':'Community garden map', 'description':'I mapped the twelve garden plots beside our library after walking the block on Saturday. Each plot has a different owner and watering schedule.', 'tags':['garden','map'], 'process_notes':'I sketched locations in a notebook, checked two addresses with a neighbor, and corrected my first map after measuring the corner fence.'}


class ScoringTests(unittest.TestCase):
    def test_weighted_known_answer(self):
        result=combine(.8,.4,.1)
        self.assertAlmostEqual(result['ai_likelihood'],.54)
        self.assertAlmostEqual(result['confidence'],.08)
        self.assertEqual(WEIGHTS,{'llm':.5,'structural':.3,'lexical':.2})

    def test_threshold_boundaries(self):
        for score,label in [(0,'likely_human'),(.2,'likely_human'),(.200001,'uncertain'),(.849999,'uncertain'),(.85,'likely_ai'),(1,'likely_ai')]:
            with self.subTest(score=score): self.assertEqual(combine(score,score,score)['attribution'],label)
        self.assertEqual((AI_THRESHOLD,HUMAN_THRESHOLD),(.85,.2))

    def test_confidence_extremes(self):
        self.assertEqual(combine(.5,.5,.5)['confidence'],0)
        self.assertEqual(combine(0,0,0)['confidence'],1)
        self.assertEqual(combine(1,1,1)['confidence'],1)

    def test_all_labels_differ(self):
        labels={combine(s,s,s)['label'] for s in [0,.5,1]}
        self.assertEqual(labels,set(LABELS.values()))
        self.assertEqual(len(labels),3)

    def test_failure_guard_preserves_arithmetic(self):
        result=combine(1,1,1,['insufficient_evidence'])
        self.assertEqual(result['ai_likelihood'],1)
        self.assertEqual(result['confidence'],1)
        self.assertEqual(result['attribution'],'uncertain')

    def test_invalid_scores(self):
        for value in [-.1,1.1,float('nan'),float('inf'),True,'0.5',None]:
            with self.subTest(value=value),self.assertRaises(ValueError): combine(value,.5,.5)


class DetectorTests(unittest.TestCase):
    def test_deterministic_bounds(self):
        for text in ['', 'Hi.', 'Word '*200, *SAMPLES.values(), 'Why?! x; y; z.']:
            for detector in [structural_signal,lexical_signal]:
                with self.subTest(detector=detector.__name__,text=text[:10]):
                    result=detector(text)
                    self.assertGreaterEqual(result['score'],0);self.assertLessEqual(result['score'],1)
                    self.assertEqual(result,detector(text));self.assertIn('metrics',result)

    def test_structural_known_metrics(self):
        metrics=structural_signal('One two. One two three four.')['metrics']
        self.assertEqual(metrics['sentence_count'],2)
        self.assertEqual(metrics['mean_sentence_length'],3)
        self.assertEqual(metrics['sentence_length_variance'],1)

    def test_lexical_repetition(self):
        repeated=lexical_signal('red blue green '*20)
        diverse=lexical_signal(' '.join('word'+chr(97+i) for i in range(26)))
        self.assertGreater(repeated['metrics']['repeated_trigram_fraction'],.8)
        self.assertGreater(repeated['score'],diverse['score'])

    def test_structural_and_lexical_are_distinct(self):
        first='One two three. Four five six. Seven eight nine.'
        second='One two three four five six seven eight nine.'
        self.assertEqual(lexical_signal(first)['score'],lexical_signal(second)['score'])
        self.assertNotEqual(structural_signal(first)['score'],structural_signal(second)['score'])

    def test_short_text_shrinks(self):
        self.assertEqual(lexical_signal('')['score'],.5)
        self.assertEqual(structural_signal('')['score'],.5)
        self.assertLess(lexical_signal('hello')['metrics']['reliability'],1)

    def test_metadata_preserves_fields(self):
        structural,lexical=metadata_signals(METADATA)
        self.assertEqual(set(structural['metrics']['field_metrics']),{'title','description','process_notes'})
        self.assertIn('description_process_jaccard',lexical['metrics'])
        self.assertIn('tag_redundancy',lexical['metrics'])
        for value in [structural['score'],lexical['score']]:self.assertTrue(0<=value<=1)

    def test_parse_semantic_json(self):
        self.assertEqual(parse_llm('{"ai_likelihood":0.7,"reason":"Generic rhetoric."}')['score'],.7)

    def test_reject_bad_semantic_output(self):
        for raw in ['oops','[]','{}','{"ai_likelihood":true,"reason":"x"}',
                    '{"ai_likelihood":1.3,"reason":"x"}','{"ai_likelihood":NaN,"reason":"x"}',
                    '{"ai_likelihood":"0.5","reason":"x"}','{"ai_likelihood":0.5,"reason":""}']:
            with self.subTest(raw=raw),self.assertRaises((ValueError,TypeError)):parse_llm(raw)

    def test_semantic_missing_key_neutral(self):
        result=GroqSignal('', 'example').score({'text':'hi'},'text')
        self.assertEqual((result['score'],result['status']),(.5,'failed'))

    def test_semantic_malformed_response_neutral(self):
        client=Mock();client.chat.completions.create.return_value=SimpleNamespace(id='mock',choices=[SimpleNamespace(message=SimpleNamespace(content='bad'))])
        result=GroqSignal('', 'example',client).score({'text':'hi'},'text')
        self.assertEqual(result['error_code'],'invalid_output');self.assertEqual(result['score'],.5)

    def test_semantic_api_failure_neutral(self):
        client=Mock();client.chat.completions.create.side_effect=APIConnectionError(request=httpx.Request('POST','https://example.test'))
        result=GroqSignal('', 'example',client).score({'text':'hi'},'text')
        self.assertEqual(result['error_code'],'api_unavailable');self.assertEqual(result['score'],.5)

    def test_semantic_request_is_structured(self):
        client=Mock();client.chat.completions.create.return_value=SimpleNamespace(id='mock',choices=[SimpleNamespace(message=SimpleNamespace(content='{"ai_likelihood":0.3,"reason":"Specific details."}'))])
        signal=GroqSignal('', 'openai/gpt-oss-120b',client)
        result=signal.score(METADATA,'metadata')
        self.assertEqual(result['score'],.3)
        kwargs=client.chat.completions.create.call_args.kwargs
        self.assertTrue(kwargs['response_format']['json_schema']['strict'])
        self.assertEqual(json.loads(kwargs['messages'][1]['content'])['content'],METADATA)


class APITests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=str(Path(self.temp.name)/'test.sqlite3')
        self.semantic=Mock()
        self.semantic.score.return_value={'score':.7,'status':'ok','reason':'Offline mocked signal.'}
        self.app=create_app({'TESTING':True,'DATABASE':self.path,'GROQ_API_KEY':''},llm=self.semantic)
        self.client=self.app.test_client();self.store=self.app.extensions['store']

    def tearDown(self):self.temp.cleanup()

    def submit(self,**overrides):
        return self.client.post('/submit',json={'text':SAMPLES['clearly_ai_like'],'creator_id':'creator-test',**overrides})

    def test_valid_submit(self):
        response=self.submit();self.assertEqual(response.status_code,201)
        data=response.get_json()
        self.assertTrue({'content_id','attribution','confidence','label','ai_likelihood','llm_score','structural_score','lexical_score','status','content_type'}<=data.keys())
        self.assertEqual(set(data['signals']),{'llm','structural','lexical'})
        self.assertEqual(data['content_type'],'text')

    def test_missing_json(self):self.assertEqual(self.client.post('/submit').status_code,400)
    def test_malformed_json(self):self.assertEqual(self.client.post('/submit',data='{',content_type='application/json').status_code,400)
    def test_nonobject_json(self):self.assertEqual(self.client.post('/submit',json=['text']).status_code,400)
    def test_missing_text(self):self.assertEqual(self.client.post('/submit',json={'creator_id':'x'}).status_code,400)
    def test_empty_text(self):self.assertEqual(self.submit(text='   ').status_code,400)
    def test_wrong_text_type(self):self.assertEqual(self.submit(text=42).status_code,400)
    def test_missing_creator(self):self.assertEqual(self.client.post('/submit',json={'text':'abc'}).status_code,400)
    def test_empty_creator(self):self.assertEqual(self.submit(creator_id='').status_code,400)
    def test_invalid_creator(self):self.assertEqual(self.submit(creator_id="a'; DROP TABLE submissions;").status_code,400)
    def test_oversized_text(self):self.assertEqual(self.submit(text='x'*12001).status_code,400)
    def test_oversized_request(self):self.assertEqual(self.submit(text='x'*70000).status_code,413)

    def test_all_three_labels_reachable_over_api(self):
        for score,label in [(0,'likely_human'),(.5,'uncertain'),(1,'likely_ai')]:
            with self.subTest(label=label):
                self.semantic.score.return_value={'score':score,'status':'ok'}
                with patch('app.structural_signal',return_value={'score':score,'metrics':{}}),patch('app.lexical_signal',return_value={'score':score,'metrics':{}}):
                    data=self.submit().get_json()
                self.assertEqual(data['attribution'],label);self.assertEqual(data['label'],LABELS[label])

    def test_short_input_uncertain(self):
        self.semantic.score.return_value={'score':1.,'status':'ok'}
        data=self.submit(text='This is short.').get_json()
        self.assertEqual(data['attribution'],'uncertain');self.assertIn('fewer_than_20_word_tokens',data['uncertainty_reasons'])

    def test_failed_llm_is_logged_and_uncertain(self):
        self.semantic.score.return_value={'score':.5,'status':'failed','error_code':'invalid_output'}
        data=self.submit().get_json()
        self.assertEqual(data['attribution'],'uncertain')
        event=self.client.get('/log').get_json()['events'][0]
        self.assertEqual(event['signals']['llm']['error_code'],'invalid_output')

    def test_appeal_preserves_original(self):
        original=self.submit().get_json()
        receipt=self.client.post('/appeal',json={'content_id':original['content_id'],'creator_reasoning':'My original drafts contain dated revisions.'})
        self.assertEqual(receipt.status_code,201);self.assertTrue(receipt.get_json()['received'])
        current=self.store.get_submission(original['content_id'])
        self.assertEqual(current['status'],'under_review')
        for key in ['attribution','confidence','label','signals']:self.assertEqual(current[key],original[key])
        events=self.client.get('/log',query_string={'content_id':original['content_id']}).get_json()['events']
        self.assertEqual([e['event_type'] for e in events],['classification','appeal'])
        self.assertEqual(events[0]['status'],'classified');self.assertEqual(events[0]['current_status'],'under_review')
        self.assertEqual(events[1]['creator_reasoning'],'My original drafts contain dated revisions.')

    def test_appeal_nonexistent(self):self.assertEqual(self.client.post('/appeal',json={'content_id':str(uuid4()),'creator_reasoning':'Please review.'}).status_code,404)
    def test_appeal_invalid_uuid(self):self.assertEqual(self.client.post('/appeal',json={'content_id':'bad','creator_reasoning':'Please review.'}).status_code,400)
    def test_appeal_missing_reason(self):self.assertEqual(self.client.post('/appeal',json={'content_id':str(uuid4())}).status_code,400)
    def test_invalid_log_filter(self):self.assertEqual(self.client.get('/log?content_id=oops').status_code,400)

    def test_audit_structure(self):
        self.submit();event=self.client.get('/log').get_json()['events'][0]
        self.assertTrue({'timestamp','content_id','creator_id','attribution','confidence','ai_likelihood','llm_score','structural_score','lexical_score','label','status','content_type'}<=event.keys())

    def test_rate_limit_observed_429(self):
        responses=[self.submit() for _ in range(11)]
        self.assertEqual([x.status_code for x in responses[:10]],[201]*10)
        self.assertEqual(responses[10].status_code,429)
        self.assertEqual(responses[10].get_json()['error'],'too_many_requests')
        self.assertEqual(self.semantic.score.call_count,10)
        self.assertEqual(self.client.get('/health').status_code,200)
        self.assertEqual(SUBMISSION_LIMIT,'10 per minute;100 per day')

    def test_metadata_shares_submission_limit(self):
        for _ in range(10):self.submit()
        self.assertEqual(self.client.post('/submit-metadata',json={'creator_id':'x',**METADATA}).status_code,429)

    def test_certificate_and_later_content(self):
        payload={'creator_id':'creator-test','authorship_attestation':True,'creation_process':'I revised a handwritten draft in several passes.'}
        response=self.client.post('/verify-human',json=payload)
        self.assertEqual(response.status_code,201)
        cert=response.get_json()['verified_human_credential']
        self.assertEqual(cert['verification_status'],'self_attested')
        self.assertIn('not independently verified',cert['limitation'])
        content=self.submit().get_json()
        self.assertEqual(content['verified_human_credential']['certificate_id'],cert['certificate_id'])
        self.assertEqual(content['llm_score'],.7)
        again=self.client.post('/verify-human',json=payload).get_json()
        self.assertEqual(again['verified_human_credential']['certificate_id'],cert['certificate_id'])

    def test_certificate_requires_more_than_creator(self):
        self.assertEqual(self.client.post('/verify-human',json={'creator_id':'x'}).status_code,400)
        self.assertEqual(self.client.post('/verify-human',json={'creator_id':'x','authorship_attestation':'true','creation_process':'A process description long enough.'}).status_code,400)
        self.assertEqual(self.client.post('/verify-human',json={'creator_id':'x','authorship_attestation':True,'creation_process':'short'}).status_code,400)

    def test_analytics_empty(self):
        data=self.client.get('/analytics').get_json()
        self.assertEqual(data['total_submissions'],0);self.assertEqual(data['appeal_rate'],0);self.assertEqual(data['average_confidence'],0)

    def test_analytics_distinct_appeals(self):
        a=self.submit().get_json();b=self.submit().get_json()
        for reason in ['First appeal.','Additional explanation.']:
            self.client.post('/appeal',json={'content_id':a['content_id'],'creator_reasoning':reason})
        data=self.client.get('/analytics').get_json()
        self.assertEqual(data['total_submissions'],2);self.assertEqual(data['appeal_rate'],.5)
        self.assertEqual(data['total_appeals'],2)
        self.assertAlmostEqual(data['average_confidence'],(a['confidence']+b['confidence'])/2)
        self.assertEqual(sum(data['attribution_distribution'].values()),2)

    def test_dashboard_renders(self):
        self.submit();response=self.client.get('/dashboard')
        self.assertEqual(response.status_code,200)
        for text in [b'Attribution overview',b'Appeal rate',b'Average confidence',b'likely_ai']:self.assertIn(text,response.data)

    def test_metadata_endpoint(self):
        response=self.client.post('/submit-metadata',json={'creator_id':'meta',**METADATA})
        self.assertEqual(response.status_code,201);data=response.get_json()
        self.assertEqual(data['content_type'],'metadata');self.assertEqual(data['content'],METADATA)
        self.assertEqual(data['signals']['structural']['metrics']['mode'],'field_weighted_structure')
        self.assertEqual(data['signals']['lexical']['metrics']['mode'],'metadata_lexical_overlap')
        self.semantic.score.assert_called_once_with(METADATA,'metadata')

    def test_metadata_validation(self):
        for tags in ['tag',[],['a','A'],[1]]:
            with self.subTest(tags=tags):self.assertEqual(self.client.post('/submit-metadata',json={'creator_id':'x',**METADATA,'tags':tags}).status_code,400)
        self.assertEqual(self.client.post('/submit-metadata',json={'creator_id':'x','text':'not metadata'}).status_code,400)

    def test_storage_persists_after_new_connection(self):
        data=self.submit().get_json();other=Storage(self.path)
        self.assertEqual(other.get_submission(data['content_id']),data)

    def test_failed_event_rolls_back_submission(self):
        with patch.object(self.store,'event',side_effect=sqlite3.OperationalError('private failure')):
            response=self.submit()
        self.assertEqual(response.status_code,503)
        self.assertNotIn('private failure',response.get_data(as_text=True))
        self.assertEqual(self.store.analytics()['total_submissions'],0)

    def test_no_stack_trace_on_unexpected_error(self):
        self.semantic.score.side_effect=RuntimeError('private details')
        response=self.submit()
        self.assertEqual(response.status_code,500);self.assertNotIn('private details',response.get_data(as_text=True))

    def test_sqlite_foreign_keys(self):
        with self.assertRaises(sqlite3.IntegrityError),self.store.connection() as db:
            db.execute('INSERT INTO appeals VALUES (?,?,?,?)',('x',str(uuid4()),'now','reason'))

    def test_root_and_health(self):
        self.assertEqual(self.client.get('/').get_json()['name'],'Provenance Guard')
        self.assertEqual(self.client.get('/health').get_json()['status'],'ok')


if __name__=='__main__':unittest.main()
