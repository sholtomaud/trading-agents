"""OpenAPI and AsyncAPI documents generated from the Pydantic models.

OpenAPI cannot describe WebSocket messages, so the stream's message models are added to the
OpenAPI components as well, and the stream itself is described in an AsyncAPI 3.0 document
that references the same schemas.
"""
from __future__ import annotations

from typing import Any

from pydantic.json_schema import models_json_schema

from . import __version__
from .models import STREAM_MESSAGES, LiveMessage, MarketsMessage

REF = '#/components/schemas/{model}'
TITLE = 'Trading Agents'


def stream_schemas() -> dict[str, Any]:
    """JSON schemas of every stream message and the objects they contain, keyed by model name."""
    _, top = models_json_schema([(m, 'serialization') for m in (*STREAM_MESSAGES, LiveMessage, MarketsMessage)], ref_template=REF)
    return top.get('$defs', {})


def add_stream_components(openapi: dict[str, Any]) -> dict[str, Any]:
    schemas = openapi.setdefault('components', {}).setdefault('schemas', {})
    for name, schema in stream_schemas().items():
        schemas.setdefault(name, schema)
    schemas['StreamMessage'] = {
        'oneOf': [{'$ref': REF.format(model=m.__name__)} for m in STREAM_MESSAGES],
        'discriminator': {'propertyName': 'type',
                          'mapping': {m.model_fields['type'].default: REF.format(model=m.__name__)
                                      for m in STREAM_MESSAGES}},
        'title': 'StreamMessage',
    }
    openapi['components']['schemas'] = dict(sorted(schemas.items()))
    return openapi


def asyncapi() -> dict[str, Any]:
    schemas = stream_schemas()
    messages = {}
    for m in STREAM_MESSAGES:
        kind = m.model_fields['type'].default
        messages[kind] = {
            'name': kind,
            'title': m.__name__,
            'summary': (m.__doc__ or '').strip() or None,
            'contentType': 'application/json',
            'payload': {'$ref': REF.format(model=m.__name__)},
        }
        if messages[kind]['summary'] is None:
            del messages[kind]['summary']
    refs = {k: {'$ref': f'#/components/messages/{k}'} for k in messages}
    messages['live'] = {'name': 'live', 'title': 'LiveMessage', 'summary': (LiveMessage.__doc__ or '').strip(),
                        'contentType': 'application/json', 'payload': {'$ref': REF.format(model='LiveMessage')}}
    messages['markets'] = {'name': 'markets', 'title': 'MarketsMessage', 'summary': (MarketsMessage.__doc__ or '').strip(),
                           'contentType': 'application/json', 'payload': {'$ref': REF.format(model='MarketsMessage')}}
    return {
        'asyncapi': '3.0.0',
        'info': {'title': f'{TITLE} stream', 'version': __version__,
                 'description': 'Server-to-client stream on /ws. The first message on every connection is a '
                                'snapshot; seq increases by one per broadcast message for the life of the '
                                'server process. See docs/schema-v0.md.'},
        'defaultContentType': 'application/json',
        'channels': {'stream': {'address': '/ws', 'messages': refs},
                     'live': {'address': '/ws/live', 'messages': {'live': {'$ref': '#/components/messages/live'}}},
                     'markets': {'address': '/ws/markets', 'messages': {'markets': {'$ref': '#/components/messages/markets'}}}},
        'operations': {'receiveStream': {'action': 'send', 'channel': {'$ref': '#/channels/stream'},
                                         'messages': [{'$ref': f'#/channels/stream/messages/{k}'} for k in refs]},
                       'receiveLive': {'action': 'send', 'channel': {'$ref': '#/channels/live'},
                                       'messages': [{'$ref': '#/channels/live/messages/live'}]},
                       'receiveMarkets': {'action': 'send', 'channel': {'$ref': '#/channels/markets'},
                                          'messages': [{'$ref': '#/channels/markets/messages/markets'}]}},
        'components': {'messages': messages, 'schemas': dict(sorted(schemas.items()))},
    }
