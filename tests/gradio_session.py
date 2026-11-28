"""Stateful Gradio multipart uploads and component-event dispatch for GUI tests."""

from contextlib import ExitStack
from uuid import uuid4

import gradio as gr
from fastapi.encoders import jsonable_encoder
from gradio.state_holder import SessionState


class GradioSession:
    """Send multipart files and dispatch events selected by the live component wiring."""

    def __init__(self, client, screen):
        self.client = client
        self.screen = screen
        self.hash = uuid4().hex
        self.state = SessionState(screen)
        config = screen.config
        self.ids = {c['props'].get('elem_id'): c['id'] for c in config['components']}
        self.values = {c['id']: c['props'].get('value') for c in config['components']}
        self.events = {(component, kind): event for event in config['dependencies']
                       for component, kind in event['targets']}

    def get(self, component):
        return self.values[self.ids[component]]

    def set(self, component, value):
        self.values[self.ids[component]] = value

    def trigger(self, component, kind='click'):
        event = self.events[self.ids[component], kind]

        async def dispatch():
            values = [self.values[i] for i in event['inputs']]
            return await self.screen.process_api(event['id'], values, state=self.state,
                                                 request=gr.Request(session_hash=self.hash),
                                                 session_hash=self.hash)

        result = self.client.portal.call(dispatch)
        for key, value in zip(event['outputs'], jsonable_encoder(result['data']), strict=True):
            if isinstance(value, dict) and value.get('__type__') == 'update':
                if 'value' in value:
                    self.values[key] = value['value']
            else:
                self.values[key] = value

    def upload(self, paths):
        with ExitStack() as streams:
            files = [('files', (p.name, streams.enter_context(p.open('rb')),
                                'application/octet-stream')) for p in paths]
            response = self.client.post('/gradio_api/upload', files=files)
        response.raise_for_status()
        for source, uploaded in zip(paths, response.json(), strict=True):
            component = source.suffix[1:] + '-upload'
            self.set(component, {'path': uploaded, 'orig_name': source.name,
                                 'meta': {'_type': 'gradio.FileData'}})
            self.trigger(component, 'upload')
