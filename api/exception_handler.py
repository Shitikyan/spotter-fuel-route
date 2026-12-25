"""One error shape for every API error: {"error": {"code", "message", "field"?, "fields"?}}.

Handles DRF's own errors (validation, throttling, 404...) and the planner's domain errors,
so views never build error responses by hand. The planner itself stays free of HTTP code:
each ``PlannerError`` subclass only declares its ``code`` and ``status_code``.
"""
import logging
from typing import Any

from rest_framework import exceptions
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from planner.services.exceptions import PlannerError

logger = logging.getLogger(__name__)


def _flatten(detail) -> dict[str, list[str]]:
    if isinstance(detail, dict):
        return {k: [str(m) for m in (v if isinstance(v, list) else [v])] for k, v in detail.items()}
    return {'non_field_errors': [str(m) for m in (detail if isinstance(detail, list) else [detail])]}


def api_exception_handler(exc, context):
    if isinstance(exc, PlannerError):
        logger.info('plan rejected: %s', exc, extra={'event': 'plan_error', 'code': exc.code, 'field': exc.field})
        error: dict[str, Any] = {'code': exc.code, 'message': str(exc)}
        if exc.field:
            error['field'] = exc.field
        return Response({'error': error}, status=exc.status_code)

    response = drf_exception_handler(exc, context)
    if response is None:
        return None
    if isinstance(exc, exceptions.ValidationError):
        fields = _flatten(exc.detail)
        first_field, messages = next(iter(fields.items()))
        error = {'code': 'validation_error', 'message': f'{first_field}: {messages[0]}', 'fields': fields}
        if first_field != 'non_field_errors':
            error['field'] = first_field
    else:
        error = {'code': getattr(exc, 'default_code', 'error'), 'message': str(getattr(exc, 'detail', exc))}
    response.data = {'error': error}
    return response
