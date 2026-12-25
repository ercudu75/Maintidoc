"""Ouvrir le graphe LangGraph de MaintiDoc dans LangSmith Studio (démo locale)."""
import os
import sys

from maintidoc.config import PROJECT_ROOT
from maintidoc.observability import langsmith_settings

CLI = 'langgraph-cli[inmem]==0.5.2'


def main():
    if os.environ.get('MAINTIDOC_IDENTITY_DB'):
        raise SystemExit('LangSmith Studio est réservé à la démo locale sans comptes.')
    settings = langsmith_settings()
    if not settings:
        raise SystemExit('Renseigner LANGSMITH_API_KEY et LANGSMITH_TRACING=true dans .env.')
    paths = [str(PROJECT_ROOT / 'src'), str(PROJECT_ROOT / 'scripts')]
    env = {**os.environ, 'PYTHONPATH': os.pathsep.join(paths), 'LANGSMITH_TRACING': 'true',
           'LANGSMITH_API_KEY': settings['api_key'], 'LANGSMITH_ENDPOINT': settings['endpoint'],
           'LANGSMITH_PROJECT': settings['project']}
    os.chdir(PROJECT_ROOT)
    # Une demande à la fois : les modèles locaux occupent déjà la mémoire du Mac.
    os.execvpe('uv', ['uv', 'run', '--locked', '--all-extras', '--no-sync', '--with', CLI, 'langgraph', 'dev',
                      '--config', 'langgraph.json', '--host', '127.0.0.1', '--port', '2024', '--no-reload',
                      '--allow-blocking', '--n-jobs-per-worker', '1', *sys.argv[1:]], env)


if __name__ == '__main__':
    main()
