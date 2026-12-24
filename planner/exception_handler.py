"""One error shape for every API error: {"error": {"code", "message", "field"?, "fields"?}}."""
from rest_framework import exceptions
from rest_framework.views import exception_handler as drf_exception_handler


def _flatten(detail) -> dict[str, list[str]]:
    if isinstance(detail, dict):
        return {k: [str(m) for m in (v if isinstance(v, list) else [v])] for k, v in detail.items()}
    return {'non_field_errors': [str(m) for m in (detail if isinstance(detail, list) else [detail])]}


def api_exception_handler(exc, context):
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
