"""Local Provenance Guard API; create_app supports isolated offline testing."""
import re
import sqlite3
from uuid import UUID, uuid4
from flask import Flask, jsonify, render_template, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.exceptions import HTTPException
from config import settings, SUBMISSION_LIMIT, MIN_TOKENS, PORT
from detectors import GroqSignal, structural_signal, lexical_signal, metadata_signals, words
from scoring import combine
from storage import Storage, timestamp


class InputError(ValueError):
    pass


def body() -> dict:
    if not request.is_json:
        raise InputError('Send a JSON object with Content-Type application/json.')
    payload = request.get_json()
    if not isinstance(payload, dict):
        raise InputError('The JSON body must be an object.')
    return payload


def text_field(payload: dict, name: str, maximum=12000, minimum=1) -> str:
    value = payload.get(name)
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum:
        raise InputError(f'{name} must contain {minimum}–{maximum} characters.')
    return value.strip()


def creator(payload: dict) -> str:
    value = text_field(payload, 'creator_id', maximum=128)
    if not re.fullmatch(r'[A-Za-z0-9_.@-]+', value):
        raise InputError('creator_id may contain letters, digits, _, ., @, and -.')
    return value


def content_uuid(value) -> str:
    try:
        if not isinstance(value, str): raise ValueError
        return str(UUID(value))
    except (ValueError, AttributeError):
        raise InputError('content_id must be a valid UUID.') from None


def create_app(overrides=None, llm=None) -> Flask:
    app = Flask(__name__)
    app.config.update(settings())
    app.config.update(overrides or {})
    app.json.sort_keys = False
    store = Storage(app.config['DATABASE'])
    semantic = llm or GroqSignal(app.config['GROQ_API_KEY'], app.config['GROQ_MODEL'])
    limiter = Limiter(get_remote_address, app=app, storage_uri='memory://', default_limits=[])
    submission_limit = limiter.shared_limit(SUBMISSION_LIMIT, scope='submissions')
    app.extensions['store'] = store
    app.extensions['semantic'] = semantic

    def classify(content: dict, creator_id: str, kind: str) -> dict:
        if kind == 'text':
            structure = structural_signal(content['text'])
            lexical = lexical_signal(content['text'])
            token_count = len(words(content['text']))
        else:
            structure, lexical = metadata_signals(content)
            token_count = lexical['metrics']['token_count']
        semantic_result = semantic.score(content, kind)
        reasons = []
        if semantic_result['status'] != 'ok': reasons.append('semantic_signal_failed')
        if token_count < MIN_TOKENS: reasons.append('fewer_than_20_word_tokens')
        result = combine(semantic_result['score'], structure['score'], lexical['score'], reasons)
        record = {'content_id': str(uuid4()), 'creator_id': creator_id, 'timestamp': timestamp(),
                  'content_type': kind, 'status': 'classified', 'content': content, **result,
                  'signals': {'llm': semantic_result, 'structural': structure, 'lexical': lexical},
                  'verified_human_credential': store.certificate(creator_id)}
        store.save_submission(record)
        return record

    @app.get('/')
    def index():
        return jsonify(name='Provenance Guard', dashboard='/dashboard', health='/health')

    @app.get('/health')
    def health():
        with store.connection() as db: db.execute('SELECT 1')
        return jsonify(status='ok', model=app.config['GROQ_MODEL'],
                       semantic_configured=bool(app.config['GROQ_API_KEY']), rate_limit=SUBMISSION_LIMIT)

    @app.post('/submit')
    @submission_limit
    def submit():
        payload = body(); identifier = creator(payload)
        return jsonify(classify({'text': text_field(payload, 'text')}, identifier, 'text')), 201

    @app.post('/submit-metadata')
    @submission_limit
    def submit_metadata():
        payload = body(); identifier = creator(payload)
        fields = {k: text_field(payload, k, maximum=200 if k=='title' else 6000)
                  for k in ('title', 'description', 'process_notes')}
        tags = payload.get('tags')
        if (not isinstance(tags, list) or not 1 <= len(tags) <= 20 or
                any(not isinstance(t, str) or not 1 <= len(t.strip()) <= 64 for t in tags)):
            raise InputError('tags must be a list of 1–20 nonempty strings, each at most 64 characters.')
        fields['tags'] = [t.strip() for t in tags]
        if len({t.casefold() for t in fields['tags']}) != len(tags):
            raise InputError('tags must be distinct, ignoring case.')
        return jsonify(classify(fields, identifier, 'metadata')), 201

    @app.post('/appeal')
    def appeal():
        payload = body(); identifier = content_uuid(payload.get('content_id'))
        result = store.appeal(identifier, text_field(payload, 'creator_reasoning', maximum=4000))
        if result is None: return jsonify(error='content_not_found'), 404
        return jsonify(received=True, **result), 201

    @app.get('/log')
    def audit_log():
        identifier = request.args.get('content_id')
        if identifier: identifier = content_uuid(identifier)
        return jsonify(store.log(identifier))

    @app.get('/analytics')
    def analytics():
        return jsonify(store.analytics())

    @app.get('/dashboard')
    def dashboard():
        return render_template('dashboard.html', stats=store.analytics())

    @app.post('/verify-human')
    def verify_human():
        payload = body(); identifier = creator(payload)
        if payload.get('authorship_attestation') is not True:
            raise InputError('authorship_attestation must be the JSON boolean true.')
        process = text_field(payload, 'creation_process', minimum=20, maximum=2000)
        return jsonify(verified_human_credential=store.verify_human(identifier, process)), 201

    @app.errorhandler(InputError)
    def invalid(error):
        return jsonify(error='invalid_input', message=str(error)), 400

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(error=error.name.lower().replace(' ', '_'), message=error.description), error.code

    @app.errorhandler(sqlite3.Error)
    def database_error(error):
        app.logger.error('Database operation failed: %s', type(error).__name__)
        return jsonify(error='storage_unavailable', message='The request could not be stored. Try again later.'), 503

    @app.errorhandler(Exception)
    def internal_error(error):
        app.logger.error('Request failed: %s', type(error).__name__)
        return jsonify(error='internal_error', message='The request could not be completed.'), 500

    return app


if __name__ == '__main__':
    create_app().run(host='127.0.0.1', port=PORT, debug=False)
