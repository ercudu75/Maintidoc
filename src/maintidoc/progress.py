"""Measure named stages independently of answer data and checkpoints."""
from contextlib import contextmanager
import time

STAGES = frozenset({'context', 'retrieval', 'answer_setup', 'vision', 'generation', 'review',
                    'alarm_lookup', 'procedure_lookup', 'glossary_lookup', 'mcp_read', 'mcp_write'})


@contextmanager
def mark_stage(emit, stage):
    if emit is None:
        yield
        return
    emit(stage, 'running')
    try:
        yield
    except BaseException:
        emit(stage, 'interrupted')
        raise
    else:
        emit(stage, 'completed')


class StageProgress:
    """One active stage with a history that can be restored after a pause."""

    def __init__(self, steps=(), publish=None):
        self.steps = list(steps)
        self.active = None
        self.publish = publish

    def snapshot(self):
        return {'steps': self.steps, 'active': self.active}

    def event(self, stage, status):
        if stage not in STAGES:
            return
        if status == 'running':
            # The first worker event ends the preparation measured by the parent.
            self._close('completed')
            self.active = {'stage': stage, 'started': time.monotonic()}
        elif status in {'completed', 'interrupted'} and self.active and self.active['stage'] == stage:
            self._close(status)
        else:
            return
        if self.publish:
            self.publish(self.snapshot())

    def finish(self, status):
        if self.active:
            self.event(self.active['stage'], status)

    def _close(self, status):
        if self.active:
            self.steps.append({'stage': self.active['stage'], 'status': status,
                               'seconds': _elapsed(self.active['started'])})
            self.active = None


def _elapsed(started):
    return round(max(0., time.monotonic() - started), 3)


def visible_progress(snapshot, running):
    """Expose durations, rather than the worker's clock origin."""
    active = snapshot.get('active') if running else None
    return {'steps': snapshot.get('steps', []),
            'active': {'stage': active['stage'], 'seconds': _elapsed(active['started'])} if active else None}
