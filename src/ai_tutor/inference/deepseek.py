"""Explicit opt-in remote text inference. No audio, tools, downloads or fallback.

Usage is local to this provider instance. Peak tariffs are estimates, not the
provider's invoice. Unknown usage retains its conservative preflight reserve.
"""
import json
import os
import random
import ssl
from time import monotonic, sleep, time
from email.utils import parsedate_to_datetime
from decimal import Decimal, InvalidOperation
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from http.client import HTTPException
from .llm import fit_messages
from .provider import ProviderUnavailable

ENDPOINT = 'https://api.deepseek.com/chat/completions'
# Peak USD per million tokens, expressed as integer nanodollars per token.
RATES = {'deepseek-flash': (6, 300, 1200), 'deepseek-v4-pro': (44, 1320, 3960)}
MAX_BODY = 2 * 1024 * 1024


class CloudError(ValueError):
    """Safe user-facing error; does not contain request content or credentials."""


class CloudTransportError(ProviderUnavailable):
    """Sanitized, classified transport failure; never contains payload or key."""
    def __init__(self, message, *, kind, phase, retryable=False, status=None, retry_after=None):
        super().__init__(message)
        self.kind, self.phase = kind, phase
        self.retryable, self.status, self.retry_after = retryable, status, retry_after


def retry_after_seconds(headers):
    raw = headers.get('Retry-After') if headers else None
    if not raw:
        return None
    try:
        if raw.strip().isdigit():
            return float(int(raw))
        return max(0., parsedate_to_datetime(raw).timestamp() - time())
    except (ValueError, TypeError, OverflowError):
        return None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise CloudError('Duplicate JSON field')
        result[key] = value
    return result


def bad_constant(_):
    raise CloudError('Non-finite JSON value')


def parse_json(raw):
    try:
        return json.loads(raw, object_pairs_hook=pairs, parse_constant=bad_constant)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise CloudError('Invalid JSON response from DeepSeek') from None


def validate_schema(value, schema):
    """Validate the subset actually used by the tutor's guided schemas.

    Unsupported schema keywords fail closed, rather than silently accepting a
    response. Business/semantic validation remains with the existing engines.
    """
    supported = {'type', 'properties', 'required', 'additionalProperties', 'items',
                 'minItems', 'maxItems', 'minLength', 'maxLength', 'minimum', 'maximum', 'enum'}
    if set(schema) - supported:
        raise CloudError('Unsupported structured schema')
    typ = schema.get('type')
    if typ == 'object':
        ok = isinstance(value, dict)
        if ok:
            props = schema.get('properties', {})
            ok = set(schema.get('required', [])) <= value.keys()
            if schema.get('additionalProperties') is False:
                ok = ok and value.keys() <= props.keys()
            if ok:
                for key in value.keys() & props.keys():
                    validate_schema(value[key], props[key])
    elif typ == 'array':
        ok = isinstance(value, list) and schema.get('minItems', 0) <= len(value) <= schema.get('maxItems', MAX_BODY)
        if ok:
            for item in value:
                validate_schema(item, schema['items'])
    elif typ == 'string':
        ok = isinstance(value, str) and schema.get('minLength', 0) <= len(value) <= schema.get('maxLength', MAX_BODY)
    elif typ == 'integer':
        ok = type(value) is int and schema.get('minimum', -float('inf')) <= value <= schema.get('maximum', float('inf'))
    else:
        raise CloudError('Unsupported structured schema type')
    if not ok or ('enum' in schema and value not in schema['enum']):
        raise CloudError('DeepSeek response does not satisfy the tutor schema')


def estimate_tokens(messages):
    # No local model/tokenizer download. Deliberately only an estimate: API
    # usage is authoritative. Bound wire size separately and trim whole turns.
    return 32 + sum(16 + (len(m['content'].encode('utf-8')) + 2)//3 for m in messages)


def byte_bound(messages):
    return 128 + sum(64 + len(m['content'].encode('utf-8')) for m in messages)


def usage_values(usage):
    if not isinstance(usage, dict):
        return None
    prompt, output = usage.get('prompt_tokens'), usage.get('completion_tokens')
    hit = usage.get('prompt_cache_hit_tokens', 0)
    if any(type(n) is not int or n < 0 for n in (prompt, output, hit)) or hit > prompt:
        return None
    return prompt, hit, output


class DeepSeek:
    def __init__(self, config, *, api_key=None, opener=None):
        self.config = config
        self.model = config.deepseek_model
        if self.model not in RATES:
            raise CloudError('Unknown DeepSeek model')
        self._key = (api_key if api_key is not None else os.environ.get('DEEPSEEK_API_KEY', '')).strip()
        if not self._key or any(not 33 <= ord(c) <= 126 for c in self._key):
            raise CloudError('Set DEEPSEEK_API_KEY before starting cloud mode')
        try:
            budget = Decimal(str(config.deepseek_budget_usd))
            if not budget.is_finite() or not 0 < budget <= 1000:
                raise InvalidOperation
            self._budget = int(budget * 10**9)
        except (InvalidOperation, ValueError, OverflowError):
            raise CloudError('DeepSeek session budget must be positive and at most $1000') from None
        if self._budget <= 0:
            raise CloudError('DeepSeek session budget is too small')
        self._open = opener or build_opener(NoRedirect()).open
        # Interactive V2 may opt in. Diagnostics and legacy streaming keep
        # their one-attempt behavior; no retry after emitted text/audio.
        self.structured_retries = 0
        self.on_retry = None
        self.requests = self.prompt_tokens = self.cache_hits = self.completion_tokens = 0
        self._spent = self._unknown = self.unknown_requests = 0
        self.reset()

    def reset(self):
        # Session cost is deliberately NOT reset when conversation/voice resets.
        self.last_prompt_tokens = self.last_reused = 0
        self.last_finish_reason = None

    def usage_snapshot(self):
        return {'provider': 'deepseek', 'model': self.model, 'requests': self.requests,
                'prompt_tokens': self.prompt_tokens, 'cached_prompt_tokens': self.cache_hits,
                'completion_tokens': self.completion_tokens, 'unknown_requests': self.unknown_requests,
                'estimated_peak_usd': self._spent / 10**9,
                'unknown_reserve_usd': self._unknown / 10**9,
                'budget_remaining_usd': max(0, self._budget-self._spent-self._unknown)/10**9,
                'session_budget_usd': self._budget / 10**9}

    def _messages(self, system, history, user):
        # Same whole-turn policy as local LLM. A byte ceiling also bounds wire
        # traffic; a long current request fails rather than being silently cut.
        def render(messages):
            return range(max(estimate_tokens(messages), (byte_bound(messages)+3)//4))
        messages, estimated = fit_messages(render, system, history, user, self.config.context_tokens)
        self.last_prompt_tokens = len(estimated)  # replaced with actual usage if returned
        self.last_reused = 0
        return messages

    def _reserve(self, messages, output_limit):
        _, miss, out = RATES[self.model]
        reserve = byte_bound(messages)*miss + output_limit*out
        if self._spent + self._unknown + reserve > self._budget:
            raise ProviderUnavailable('DeepSeek: достигнут лимит расходов сеанса. Перезапусти приложение в локальном режиме или явно увеличь бюджет.')
        self.requests += 1
        return reserve

    def _account(self, usage, reserve):
        values = usage_values(usage)
        if values is None:
            self.unknown_requests += 1
            self._unknown += reserve
        else:
            prompt, hit, output = values
            rate_hit, miss, out = RATES[self.model]
            self.prompt_tokens += prompt
            self.cache_hits += hit
            self.completion_tokens += output
            self.last_prompt_tokens, self.last_reused = prompt, hit
            self._spent += hit*rate_hit + (prompt-hit)*miss + output*out
        # No response content or credentials are logged.
        print('DeepSeek usage: ' + json.dumps(self.usage_snapshot()), flush=True)

    def _request(self, messages, max_tokens, *, stream, structured=False):
        payload = {'model': self.model, 'messages': messages, 'max_tokens': max_tokens,
                   'thinking': {'type': 'disabled'}, 'temperature': 0.0 if structured else 0.3,
                   'stream': stream}
        if structured:
            payload['response_format'] = {'type': 'json_object'}
        if stream:
            payload['stream_options'] = {'include_usage': True}
        return Request(ENDPOINT, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                       headers={'Authorization': 'Bearer '+self._key, 'Content-Type': 'application/json',
                                'Accept': 'text/event-stream' if stream else 'application/json'}, method='POST')

    def _network_error(self, exc, phase='stream'):
        if isinstance(exc, HTTPError):
            code = exc.code
            delay = retry_after_seconds(exc.headers)
            exc.close()
            return CloudTransportError(
                f'DeepSeek HTTP {code}. Проверь ключ, баланс, лимиты или доступность сервиса.',
                kind='http_error', phase=phase, status=code, retry_after=delay,
                retryable=code in (408, 429, 500, 502, 503, 504))
        cause = exc.reason if isinstance(exc, URLError) else exc
        kind = 'timeout' if isinstance(cause, TimeoutError) else (
            'tls_error' if isinstance(cause, ssl.SSLError) else 'connection')
        return CloudTransportError(
            'DeepSeek: ошибка соединения или тайм-аут. Локальная модель автоматически не запускается.',
            kind=kind, phase=phase, retryable=kind != 'tls_error')

    def stream(self, system, history, user, reference=''):
        self.reset()
        if reference:
            user += '\n\n[Reference material: use only if relevant]\n'+reference+'\n[/Reference material]'
        messages = self._messages(system, history, user)
        limit = self.config.max_tokens
        request = self._request(messages, limit, stream=True)
        reserve = self._reserve(messages, limit)
        usage, done, seen_text = None, False, False
        size = 0
        try:
            with self._open(request, timeout=30) as response:
                while True:
                    line = response.readline(MAX_BODY+1)
                    if not line:
                        break
                    size += len(line)
                    if size > MAX_BODY:
                        raise CloudError('DeepSeek stream too large')
                    if not line.startswith(b'data:'):
                        continue
                    data = line[5:].strip()
                    if data == b'[DONE]':
                        done = True
                        break
                    event = parse_json(data)
                    if not isinstance(event, dict) or 'error' in event:
                        raise CloudError('DeepSeek returned an invalid stream event')
                    if event.get('usage') is not None:
                        usage = event['usage']
                    choices = event.get('choices', [])
                    if not isinstance(choices, list) or len(choices)>1:
                        raise CloudError('Invalid DeepSeek choices')
                    if not choices:
                        continue
                    choice = choices[0]
                    if not isinstance(choice, dict) or not isinstance(choice.get('delta', {}), dict):
                        raise CloudError('Invalid DeepSeek delta')
                    if choice.get('finish_reason') is not None:
                        self.last_finish_reason = choice['finish_reason']
                    content = choice.get('delta', {}).get('content')
                    if content is not None and not isinstance(content, str):
                        raise CloudError('Invalid DeepSeek text')
                    if content:
                        seen_text = True
                        yield content
            if not done or self.last_finish_reason != 'stop' or not seen_text:
                raise ProviderUnavailable('DeepSeek: неполный или прерванный ответ; реплика не сохранена.')
        except (OSError, URLError, HTTPException) as exc:
            raise self._network_error(exc) from None
        finally:
            self._account(usage, reserve)

    def extract(self, system, user):
        return self._extract(system, user)

    def extract_structured(self, system, user, schema):
        return self._extract(system, user, schema)

    def _extract(self, system, user, schema=None):
        # The structured result has not been emitted or committed by the
        # caller. Every physical attempt reserves its own potential cost.
        # Hard-cap the policy even if a caller sets a higher value.
        for attempt in range(1 + int(self.structured_retries == 1)):
            started = monotonic()
            try:
                return self._extract_once(system, user, schema)
            except CloudTransportError as exc:
                delay = max(random.uniform(.3, .7), exc.retry_after or 0.)
                retry = (attempt == 0 and self.structured_retries == 1
                         and exc.retryable and delay <= 3.)
                print('DeepSeek transport: ' + json.dumps({
                    'kind': exc.kind, 'phase': exc.phase, 'http_status': exc.status,
                    'attempt': attempt + 1, 'elapsed_s': round(monotonic()-started, 3),
                    'will_retry': retry}), flush=True)
                if not retry:
                    raise
                if self.on_retry:
                    self.on_retry()
                sleep(delay)

    def _extract_once(self, system, user, schema=None):
        self.reset()
        system += '\nReturn only a JSON object, without Markdown.'
        if schema is not None:
            system += '\nJSON schema: '+json.dumps(schema, ensure_ascii=False, separators=(',', ':'))
        messages = self._messages(system, [], user)
        limit = 1024  # same private extraction limit as local MLX
        request = self._request(messages, limit, stream=False, structured=True)
        reserve = self._reserve(messages, limit)
        usage = None
        phase = 'connect_or_headers'
        try:
            with self._open(request, timeout=30) as response:
                phase = 'read_body'
                raw = response.read(MAX_BODY+1)
            if len(raw)>MAX_BODY:
                raise CloudError('DeepSeek response too large')
            data = parse_json(raw)
            if not isinstance(data, dict):
                raise CloudError('Invalid DeepSeek response')
            usage = data.get('usage')
            choices = data.get('choices')
            if not isinstance(choices,list) or len(choices)!=1 or not isinstance(choices[0],dict):
                raise CloudError('Invalid DeepSeek completion')
            choice = choices[0]
            self.last_finish_reason = choice.get('finish_reason')
            message = choice.get('message')
            if self.last_finish_reason != 'stop' or not isinstance(message,dict) or not isinstance(message.get('content'),str):
                raise CloudError('Incomplete DeepSeek structured response')
            raw = message['content']
            value = parse_json(raw)
            if not isinstance(value,dict):
                raise CloudError('Expected JSON object')
            if schema is not None:
                validate_schema(value, schema)
            return raw
        except (OSError, URLError, HTTPException) as exc:
            raise self._network_error(exc, phase) from None
        finally:
            self._account(usage, reserve)
