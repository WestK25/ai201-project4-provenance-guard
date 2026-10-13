"""Record the actual unittest CLI result without replacing its exit status."""
from pathlib import Path
import argparse
from datetime import datetime, timezone
import hashlib
import json
import re

ROOT=Path(__file__).resolve().parents[1]

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('log',type=Path);args=parser.parse_args()
    text=args.log.read_text()
    count=re.search(r'Ran (\d+) tests? in ([0-9.]+)s',text)
    if not count:raise SystemExit('No completed unittest result in log.')
    ok=bool(re.search(r'^OK(?: \(.*\))?$',text,re.M))
    fields={name:int(value) for name,value in re.findall(r'(failures|errors|skipped)=(\d+)',text)}
    total=int(count[1]);failed=fields.get('failures',0);errors=fields.get('errors',0);skipped=fields.get('skipped',0)
    report={'status':'PASS' if ok else 'FAIL','total':total,'passed':total-failed-errors-skipped,
            'failed':failed,'errors':errors,'skipped':skipped,'seconds':float(count[2]),
            'command':'python -m unittest discover -s tests -v','network':'Groq mocked; unit tests make no network calls.',
            'recorded_at_utc':datetime.now(timezone.utc).isoformat(),
            'tests_sha256':hashlib.sha256((ROOT/'tests/test_project.py').read_bytes()).hexdigest()}
    (ROOT/'evidence/unit_tests.json').write_text(json.dumps(report,indent=2)+'\n')
    print(report)
    if not ok:raise SystemExit(1)
