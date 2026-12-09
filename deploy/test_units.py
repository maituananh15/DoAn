import configparser
import os
from pathlib import Path
import shlex
import socket
import subprocess
import tempfile
import time
import unittest


REPO = Path(__file__).resolve().parents[1]
DEPLOY = REPO / 'deploy'
VOICE = REPO / 'hardware/esp32_voice'
SERVICES = ('rag', 'tts', 'ai', 'gateway', 'web')
DEPENDENCIES = {
    'rag': {'network-online.target'},
    'tts': set(),
    'ai': {'emily-rag.service', 'emily-tts.service'},
    'gateway': {'emily-ai.service'},
    'web': {'emily-rag.service'},
}


class UnitTests(unittest.TestCase):
    def read_unit(self, name):
        path = DEPLOY / 'systemd' / f'emily-{name}.service'
        self.assertTrue(path.is_file(), str(path))
        parser = configparser.ConfigParser(strict=False, interpolation=None)
        parser.optionxform = str
        parser.read_string(path.read_text().replace('@REPO@', str(REPO)))
        return parser

    def test_units_have_no_machine_paths(self):
        # Đường dẫn repo được điền khi cài; tệp trong git không gắn với máy hay tên người dùng nào.
        for name in SERVICES:
            with self.subTest(service=name):
                text = (DEPLOY / 'systemd' / f'emily-{name}.service').read_text()
                self.assertNotIn('/home/', text)
                self.assertIn('@REPO@', text)
        for script in ('install-services.sh', 'emily-status.sh'):
            self.assertNotIn('/home/', (DEPLOY / script).read_text())

    def test_installer_fills_in_repo_path(self):
        with tempfile.TemporaryDirectory() as home:
            bin_dir = Path(home) / 'bin'
            bin_dir.mkdir()
            fake = bin_dir / 'systemctl'
            fake.write_text('#!/bin/sh\nexit 0\n')
            fake.chmod(0o755)
            env = {**os.environ, 'HOME': home, 'PATH': f'{bin_dir}:{os.environ["PATH"]}'}
            result = subprocess.run([str(DEPLOY / 'install-services.sh')], env=env,
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            for name in SERVICES:
                with self.subTest(service=name):
                    installed = Path(home) / '.config/systemd/user' / f'emily-{name}.service'
                    text = installed.read_text()
                    self.assertNotIn('@REPO@', text)
                    self.assertIn(f'WorkingDirectory={REPO}/', text)
                    self.assertEqual(oct(installed.stat().st_mode & 0o777), '0o644')

    def test_service_defaults(self):
        for name in SERVICES:
            with self.subTest(service=name):
                unit = self.read_unit(name)
                for key, value in {
                    'Restart': 'on-failure', 'RestartSec': '10',
                    'UMask': '0077', 'NoNewPrivileges': 'true',
                }.items():
                    self.assertEqual(unit['Service'][key], value)
                self.assertEqual(unit['Install']['WantedBy'], 'default.target')
                workdir = Path(unit['Service']['WorkingDirectory'])
                self.assertTrue(workdir.is_absolute())
                self.assertTrue(workdir.is_dir())

    def test_memory_pressure_kills_other_apps_first(self):
        # 29/11 23:48: systemd-oomd ngắt emily-rag rồi emily-tts khi máy thiếu bộ nhớ.
        # "avoid": chỉ ngắt Emily khi không còn ứng dụng nào khác để ngắt.
        for name in SERVICES:
            with self.subTest(service=name):
                self.assertEqual(self.read_unit(name)['Service'].get('ManagedOOMPreference'), 'avoid')

    def test_commands_exist_and_are_executable(self):
        for name in SERVICES:
            with self.subTest(service=name):
                service = self.read_unit(name)['Service']
                self.assertIn('ExecStart', service)
                for key in ('ExecStart', 'ExecStartPre'):
                    if key in service:
                        executable = Path(shlex.split(service[key])[0])
                        self.assertTrue(executable.is_absolute())
                        self.assertTrue(executable.is_file(), str(executable))
                        self.assertTrue(os.access(executable, os.X_OK), str(executable))

    def test_dependencies(self):
        for name in SERVICES:
            with self.subTest(service=name):
                unit = self.read_unit(name)['Unit']
                for key in ('After', 'Wants'):
                    self.assertEqual(set(unit.get(key, '').split()), DEPENDENCIES[name])

    def test_backend_commands_and_timeouts(self):
        for name, script in (
            ('rag', 'run_rag_hybrid.sh'), ('tts', 'run_tts.sh'),
            ('ai', 'start_pc.sh'),
        ):
            with self.subTest(service=name):
                service = self.read_unit(name)['Service']
                self.assertEqual(shlex.split(service['ExecStart']), [str(VOICE / script)])
                if name in ('rag', 'tts'):
                    self.assertEqual(service['TimeoutStartSec'], '300')
        self.assertEqual(
            shlex.split(self.read_unit('rag')['Service']['ExecStartPre']),
            [str(DEPLOY / 'wait-port.py'), '127.0.0.1', '6333', '180'],
        )

    def test_ai_waits_for_tts(self):
        # pc_ai builds its filler clips once at start; TTS must already listen.
        service = self.read_unit('ai')['Service']
        self.assertEqual(shlex.split(service['ExecStartPre']),
                         [str(DEPLOY / 'wait-port.py'), '127.0.0.1', '3636', '240'])
        self.assertEqual(service['TimeoutStartSec'], '300')

    def test_gateway_store_and_conflict(self):
        unit = self.read_unit('gateway')
        self.assertEqual(unit['Unit']['Conflicts'], 'bao-gateway.service')
        self.assertEqual(shlex.split(unit['Service']['ExecStart']), [
            str(VOICE / 'start_emily_gateway.sh'), '--store', str(REPO / 'web_demo/emily.db'),
        ])

    def test_web_command(self):
        service = self.read_unit('web')['Service']
        self.assertEqual(service['WorkingDirectory'], str(REPO / 'web_demo'))
        self.assertEqual(shlex.split(service['ExecStart']), [
            str(REPO / '.venv/bin/gunicorn'), '--worker-class', 'gthread',
            '--workers', '2', '--threads', '8', '--timeout', '120',
            '--bind', '127.0.0.1:5050', '--access-logfile', '-', 'app:app',
        ])

    def test_no_public_bind(self):
        for name in SERVICES:
            with self.subTest(service=name):
                self.read_unit(name)
                self.assertNotIn('0.0.0.0', (DEPLOY / 'systemd' / f'emily-{name}.service').read_text())


class ScriptTests(unittest.TestCase):
    def wait_port(self, port):
        script = DEPLOY / 'wait-port.py'
        self.assertTrue(script.is_file())
        self.assertTrue(os.access(script, os.X_OK))
        self.assertEqual(script.read_text().splitlines()[0], '#!/usr/bin/python3')
        return subprocess.run(
            [str(script), '127.0.0.1', str(port), '1'],
            capture_output=True, text=True, timeout=5,
        )

    def test_wait_port_open(self):
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            result = self.wait_port(listener.getsockname()[1])
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_wait_port_closed(self):
        # Keep the port reserved without listening, avoiding a port-reuse race.
        with socket.socket() as reserved:
            reserved.bind(('127.0.0.1', 0))
            started = time.monotonic()
            result = self.wait_port(reserved.getsockname()[1])
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stderr.strip())
        self.assertGreaterEqual(time.monotonic() - started, 1)

    def test_shell_syntax(self):
        for name in ('install-services.sh', 'emily-status.sh'):
            with self.subTest(script=name):
                script = DEPLOY / name
                self.assertTrue(script.is_file())
                self.assertTrue(os.access(script, os.X_OK))
                result = subprocess.run(['bash', '-n', str(script)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
