"""Exercise the documented installed CLI without the test source-path override."""
import os
import sqlite3
import subprocess
import sys


def test_installed_admin_bootstrap_without_pythonpath(tmp_path):
    environment = dict(os.environ)
    environment.pop('PYTHONPATH', None)
    environment['MAINTIDOC_DATA'] = str(tmp_path / 'data')
    command = [sys.executable, '-m', 'maintidoc.identity']
    help_result = subprocess.run(command + ['--help'], env=environment, cwd=tmp_path,
                                 capture_output=True, text=True, timeout=20)
    assert help_result.returncode == 0, help_result.stderr
    assert 'bootstrap' in help_result.stdout
    created = subprocess.run(command + ['bootstrap', '--email', 'admin@example.com'],
                             input='Administrateur fictif\nMot de passe fictif installation 2026!\n',
                             env=environment, cwd=tmp_path, capture_output=True, text=True, timeout=20)
    assert created.returncode == 0, created.stderr
    assert 'Compte administrateur créé.' in created.stdout
    with sqlite3.connect(tmp_path / 'data' / 'identity.sqlite3') as database:
        email, role, digest = database.execute('SELECT email,role,password_hash FROM users').fetchone()
    assert (email, role) == ('admin@example.com', 'admin')
    assert digest.startswith('$argon2id$')
