"""One log line per request, tagged with a request id (also returned as X-Request-ID)."""
from __future__ import annotations

import logging
import re
import time
import uuid

logger = logging.getLogger('requests')
_VALID_ID = re.compile(r'^[A-Za-z0-9._-]{1,64}$')


class RequestLogMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.headers.get('X-Request-ID', '')
        request.id = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex[:16]
        started = time.perf_counter()
        response = self.get_response(request)
        response['X-Request-ID'] = request.id
        if request.path != '/healthz':
            logger.info('%s %s %s', request.method, request.path, response.status_code, extra={
                'request_id': request.id, 'method': request.method, 'path': request.path,
                'status': response.status_code, 'duration_ms': round((time.perf_counter() - started) * 1000, 1),
                'client_ip': request.META.get('HTTP_CF_CONNECTING_IP') or request.META.get('HTTP_X_REAL_IP')
                or request.META.get('REMOTE_ADDR'),
            })
        return response
