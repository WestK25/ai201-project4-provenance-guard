"""Local configuration; credentials come only from the environment."""
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / '.env')
MODEL = os.getenv('GROQ_MODEL', 'openai/gpt-oss-120b')
WEIGHTS = {'llm': 0.50, 'structural': 0.30, 'lexical': 0.20}
AI_THRESHOLD = 0.85
HUMAN_THRESHOLD = 0.20
SUBMISSION_LIMIT = '10 per minute;100 per day'
MIN_TOKENS = 20
PORT = int(os.getenv('PORT', '5050'))


def settings() -> dict:
    return {'DATABASE': os.getenv('DATABASE_PATH', str(ROOT / 'instance/provenance.sqlite3')),
            'GROQ_API_KEY': os.getenv('GROQ_API_KEY', ''), 'GROQ_MODEL': os.getenv('GROQ_MODEL', MODEL),
            'MAX_CONTENT_LENGTH': 65536, 'RATELIMIT_HEADERS_ENABLED': True,
            'JSON_SORT_KEYS': False}
