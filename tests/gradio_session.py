"""Stateful Gradio multipart uploads and component-event dispatch for GUI tests."""

from contextlib import ExitStack
from uuid import uuid4


class GradioSession:
    """Send multipart files and dispatch events selected by the live component wiring."""

    def __init__(self, client, screen):
        self.client = client
        self.hash = uuid4().hex
        config = screen.config
        self.ids = {c['props'].get('elem_id'): c['id'] for c in config['components']}
        self.values = {c['id']: c['props'].get('value') for c in config['components']}
        self.events = {}
        for event in config['dependencies']:
            for target in event['targets']:
                self.events.setdefault(tuple(target), []).append(event)

    def get(self, component):
        return self.values[self.ids[component]]

    def set(self, component, value):
        self.values[self.ids[component]] = value

    def trigger(self, component, kind='click'):
        return self._trigger(self.ids[component], kind)

    def _trigger(self, component, kind):
        updates = {}
        for event in self.events[component, kind]:
            updates.update(self._dispatch(event))
        return updates

    def _dispatch(self, event):
        response = self.client.post('/gradio_api/run/' + event['api_name'], json={
            'fn_index': event['id'], 'session_hash': self.hash,
            'data': [self.values[i] for i in event['inputs']],
        })
        response.raise_for_status()
        result = response.json()
        updates = dict(zip(event['outputs'], result['data'], strict=True))
        for key, value in updates.items():
            if isinstance(value, dict) and value.get('__type__') == 'update':
                if 'value' in value:
                    self.values[key] = value['value']
            else:
                self.values[key] = value
        for component in result['changed_state_ids']:
            self._trigger(component, 'change')
        return updates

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
