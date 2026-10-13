"""Exercise real HTTP and Groq; evidence identifies all programmatic test actions."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import argparse
from datetime import datetime, timezone
import hashlib
import json
import socket
import tempfile
import threading
import time
import requests
from werkzeug.serving import make_server
from app import create_app
from config import ROOT


def save(path, value):
    path.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,default=ROOT/'evidence/live_validation.json')
    parser.add_argument('--boundary-only',action='store_true',help='Exercise an additional disclosed synthetic AI boundary probe.')
    args=parser.parse_args()
    if args.output.exists():raise SystemExit('Output exists; use a new --output path to preserve earlier evidence.')
    probes=json.loads((ROOT/'tests/validation_inputs.json').read_text())
    report={'started_at_utc':datetime.now(timezone.utc).isoformat(),
            'mode':'Real local HTTP requests and live Groq; no mocked detector.',
            'fixture_note':probes['source'],
            'action_note':'All submissions, appeal statements, and attestations in this run are programmatic synthetic test actions, not human reviews or real creator verification.',
            'prompt_sha256':hashlib.sha256((ROOT/'prompts/semantic.txt').read_bytes()).hexdigest(),
            'requests':[],'validation_samples':{},'status':'running'}
    with tempfile.TemporaryDirectory(prefix='provenance-live-') as folder:
        app=create_app({'DATABASE':str(Path(folder)/'live.sqlite3')})
        if not app.config['GROQ_API_KEY']:raise SystemExit('GROQ_API_KEY unavailable; no live results generated.')
        server=make_server('127.0.0.1',0,app,threaded=True)
        port=server.server_port;url=f'http://127.0.0.1:{port}'
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        session=requests.Session();session.trust_env=False
        def call(method,path,payload=None):
            response=session.request(method,url+path,json=payload,timeout=100)
            try:body=response.json()
            except ValueError:body={'html_length':len(response.text)}
            report['requests'].append({'method':method,'path':path,'http_status':response.status_code,
                                       'response':body,'retry_after':response.headers.get('Retry-After')})
            return response,body
        try:
            response,health=call('GET','/health');assert response.status_code==200
            report['model']=health['model']
            if args.boundary_only:
                response,item=call('POST','/submit',{'text':probes['additional_uniform_ai'],'creator_id':'synthetic-boundary-probe'})
                report['scope']='Additional synthetic boundary probe only; see live_validation.json for the complete workflow.'
                report['fixture_note']=probes['additional_uniform_ai_origin']
                report['validation_samples']['uniform_synthetic_ai']=item
                assert response.status_code==201 and item['signals']['llm']['status']=='ok'
                assert item['attribution']=='likely_ai'
                report['label_variants_observed']=[item['attribution']]
                report['status']='PASS'
                print('Synthetic boundary:', {k:item[k] for k in ['llm_score','structural_score','lexical_score','ai_likelihood','confidence','attribution']},flush=True)
                return
            for index,(name,text) in enumerate(probes['samples'].items()):
                response,item=call('POST','/submit',{'text':text,'creator_id':f'probe-{index+1}'})
                assert response.status_code==201
                report['validation_samples'][name]=item
                assert item['signals']['llm']['status']=='ok',item['signals']['llm']['error_code']
                print(name, {k:round(item[k],4) if isinstance(item[k],float) else item[k] for k in ['llm_score','structural_score','lexical_score','ai_likelihood','confidence','attribution']},flush=True)
                time.sleep(3)
            response,synthetic=call('POST','/submit',{'text':probes['additional_synthetic_ai'],'creator_id':'synthetic-pattern-probe'})
            assert response.status_code==201 and synthetic['signals']['llm']['status']=='ok'
            report['additional_synthetic_ai']=synthetic
            print('Synthetic repetitive probe:',synthetic['attribution'],round(synthetic['ai_likelihood'],4),flush=True)
            original=report['validation_samples']['formal_human_style']
            response,appeal=call('POST','/appeal',{'content_id':original['content_id'],
                'creator_reasoning':'Synthetic API test: I request review of this formal style probe; this statement is not evidence of its real authorship.'})
            assert response.status_code==201 and appeal['status']=='under_review'
            response,log=call('GET','/log?content_id='+original['content_id'])
            assert len(log['events'])==2
            assert log['events'][0]['attribution']==original['attribution']
            assert log['events'][0]['status']=='classified' and log['events'][0]['current_status']=='under_review'
            report['appeal_check']={'status':'PASS','original_content_id':original['content_id'],'appeal_id':appeal['appeal_id'],'original_decision_preserved':True,'current_status':'under_review'}
            response,credential=call('POST','/verify-human',{'creator_id':'test-attestation',
                'authorship_attestation':True,'creation_process':'Synthetic integration-test attestation describing drafting and revision; no actual human verification is claimed.'})
            assert response.status_code==201
            response,verified=call('POST','/submit',{'text':probes['samples']['casual_human_like'],'creator_id':'test-attestation'})
            assert response.status_code==201 and verified['signals']['llm']['status']=='ok'
            assert verified['verified_human_credential']['certificate_id']==credential['verified_human_credential']['certificate_id']
            report['certificate_check']={'status':'PASS','credential':credential['verified_human_credential'],'subsequent_content_id':verified['content_id'],'authorship_proof':False}
            time.sleep(3)
            metadata={'creator_id':'metadata-probe','title':'Community garden map',
                'description':'I mapped twelve garden plots beside our library after walking the block on Saturday. Each plot has a different owner and watering schedule.',
                'tags':['garden','map'],
                'process_notes':'I sketched locations in a notebook, checked two addresses with a neighbor, and corrected my first map after measuring the corner fence.'}
            response,meta=call('POST','/submit-metadata',metadata)
            assert response.status_code==201 and meta['content_type']=='metadata'
            assert meta['signals']['llm']['status']=='ok'
            assert 'field_metrics' in meta['signals']['structural']['metrics']
            report['metadata_check']={'status':'PASS','response':meta,'fixture_origin':'AI-generated synthetic metadata fixture; creation story is test data.'}
            response,analytics=call('GET','/analytics');assert response.status_code==200
            assert analytics['total_submissions']==7 and analytics['appealed_submissions']==1
            assert analytics['content_type_distribution']=={'text':6,'metadata':1}
            assert abs(analytics['appeal_rate']-1/7)<1e-12
            report['analytics_check']={'status':'PASS','response':analytics}
            response,dashboard=call('GET','/dashboard')
            assert response.status_code==200
            assert all(text in response.text for text in ['Attribution overview','Average confidence','Appeal rate'])
            report['dashboard_check']={'status':'PASS','http_status':response.status_code,'html_sha256':hashlib.sha256(response.content).hexdigest(),'html_bytes':len(response.content)}
            statuses=[]
            for _ in range(12):
                response,_=call('POST','/submit',{'creator_id':'limit-probe'})
                statuses.append(response.status_code)
                if response.status_code==429:break
            assert statuses[-1]==429
            report['rate_limit_check']={'status':'PASS','limit':'10 per minute;100 per day',
                'successful_submissions_before_probe':7,'probe_statuses':statuses,
                'note':'Malformed submissions also consume the shared IP budget; these rate-limit probes did not call Groq.'}
            response,log=call('GET','/log');assert response.status_code==200
            assert len(log['events'])==8
            report['audit_snapshot']=log
            values=list(report['validation_samples'].values())
            report['score_spread']=max(v['ai_likelihood'] for v in values)-min(v['ai_likelihood'] for v in values)
            report['confidence_spread']=max(v['confidence'] for v in values)-min(v['confidence'] for v in values)
            report['label_variants_observed']=sorted({v['attribution'] for v in [*values,synthetic,verified,meta]})
            assert report['score_spread']>.2,'Style probes produced nearly constant scores.'
            report['status']='PASS'
        except Exception as exc:
            report['status']='FAIL';report['failure_type']=type(exc).__name__
            raise
        finally:
            server.shutdown();server.server_close();thread.join(timeout=5);session.close()
            with socket.socket() as probe:report['server_stopped']=probe.connect_ex(('127.0.0.1',port))!=0
            report['finished_at_utc']=datetime.now(timezone.utc).isoformat()
            save(args.output,report)
    print('Live validation:',report['status'],'labels:',report.get('label_variants_observed'),flush=True)

if __name__=='__main__':main()
