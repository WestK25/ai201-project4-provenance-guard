"""Check uncommitted source files, local document links, and secret exclusions."""
from pathlib import Path
from datetime import datetime, timezone
import json
import re
import subprocess
from urllib.parse import unquote, urlsplit

ROOT=Path(__file__).resolve().parents[1]


def project_files():
    names = subprocess.check_output(
        ['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'], cwd=ROOT
    ).decode().split('\0')
    return sorted({ROOT / name for name in names if name and (ROOT / name).is_file() and name != '.env'})


def main():
    files=project_files();issues=[];known=''
    env=ROOT/'.env'
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith('GROQ_API_KEY='):known=line.split('=',1)[1].strip().strip('\"\'')
    patterns=[r'gsk_[A-Za-z0-9]{20,}',r'gh[pousr]_[A-Za-z0-9]{20,}',r'github_pat_[A-Za-z0-9_]{30,}',
              r'sk-(?:proj-)?[A-Za-z0-9_-]{20,}',r'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b',
              r'-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----',
              r'https?://[^\s/@:]+:[^\s/@]+@']
    for path in files:
        text=path.read_text()
        if (known and known in text) or any(re.search(pattern,text) for pattern in patterns):
            issues.append({'file':str(path.relative_to(ROOT)),'problem':'Credential-shaped content detected; value withheld.'})
    runtime_paths=['.env','.env.local','.venv','.venv.nosync/example',
                   'instance/example.sqlite3','example.sqlite3-wal','example.sqlite3-shm',
                   'example.db','example.db-journal','__pycache__/example.pyc','example.log']
    ignored=subprocess.run(['git','check-ignore',*runtime_paths],cwd=ROOT,text=True,capture_output=True)
    runtime_ignored={path:path in ignored.stdout.splitlines() for path in runtime_paths}
    if ignored.returncode or not all(runtime_ignored.values()):
        issues.append({'problem':'Runtime or credential ignore rule missing.'})
    example=dict(line.split('=',1) for line in (ROOT/'.env.example').read_text().splitlines()
                 if line.strip() and not line.lstrip().startswith('#'))
    example_safe=example=={'GROQ_API_KEY':'your_key_here','GROQ_MODEL':'openai/gpt-oss-120b','PORT':'5050'}
    example_visible=subprocess.run(['git','check-ignore','--quiet','.env.example'],cwd=ROOT).returncode==1
    if not example_safe:issues.append({'problem':'.env.example differs from the documented nonsecret defaults.'})
    if not example_visible:issues.append({'problem':'.env.example must remain eligible for version control.'})
    tracked=subprocess.check_output(['git','ls-files'],cwd=ROOT,text=True).splitlines()
    if '.env' in tracked:issues.append({'problem':'.env is tracked.'})
    links=0
    for path in [ROOT/'README.md',ROOT/'planning.md',ROOT/'evidence/rubric_audit.md']:
        if not path.exists():issues.append({'file':path.name,'problem':'Required documentation missing.'});continue
        for target in re.findall(r'!?\[[^\]]*\]\(([^)]+)\)',path.read_text()):
            url=urlsplit(target)
            if url.scheme or url.netloc or not url.path:continue
            links+=1
            if not (path.parent/unquote(url.path)).exists():issues.append({'file':path.name,'problem':'Broken local link','target':target})
    report={'status':'PASS' if not issues else 'FAIL','checked_at_utc':datetime.now(timezone.utc).isoformat(),'files_scanned':len(files),'known_key_checked':bool(known),
            'local_document_links_checked':links,'env_ignored':'.env' in ignored.stdout.splitlines(),
            'runtime_ignore_checks':runtime_ignored,'env_example_safe':example_safe,'env_example_not_ignored':example_visible,
            'issues':issues,'secret_values_printed':False}
    (ROOT/'evidence/security_check.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
    if issues:raise SystemExit(1)

if __name__=='__main__':main()
