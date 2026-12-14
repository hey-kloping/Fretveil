"""Install and launch the portable Fretveil studio. Requires only the stdlib to start."""
import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
VENV = ROOT / '.venv'
PYTHON = VENV / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def run(*args):
    subprocess.run(args, check=True)


def prerequisites(install, solo):
    tools = ['node', 'ffmpeg', 'ffprobe']
    if install:
        tools.append('npm')
        if not solo:
            tools.append('curl')
    missing = [name for name in tools if not shutil.which(name)]
    if missing:
        raise SystemExit('Missing from PATH: ' + ', '.join(missing) + '. See README.md.')
    version = subprocess.check_output(['node', '-p', 'process.versions.node'], text=True)
    if int(version.split('.')[0]) < 22:
        raise SystemExit('Install Node.js 22 or newer and reopen the terminal.')
    encoders = subprocess.check_output(['ffmpeg', '-hide_banner', '-encoders'])
    if b' libx264 ' not in encoders or b' aac ' not in encoders:
        raise SystemExit('Install an FFmpeg build with libx264 and AAC encoding. See README.md.')


def install(solo):
    if sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32:
        raise SystemExit('Run this installer with 64-bit Python 3.12. See README.md.')
    if not PYTHON.is_file():
        print('Creating .venv', flush=True)
        run(sys.executable, '-m', 'venv', VENV)
    version = subprocess.check_output([PYTHON, '-c', 'import sys; print(sys.version_info[:2])'], text=True)
    if version.strip() != '(3, 12)':
        raise SystemExit('The existing .venv uses another Python version. Extract into a fresh folder.')
    pip = [PYTHON, '-m', 'pip', '--disable-pip-version-check', '--timeout', '90']
    if not solo and sys.platform in ('win32', 'linux') and platform.machine().lower() in ('amd64', 'x86_64'):
        # Avoid downloading CUDA libraries that the current inference path won't use.
        torch = [s for s in Path('requirements.txt').read_text().splitlines() if s.startswith('torch')]
        run(*pip, 'install', '--no-deps', '--index-url', 'https://download.pytorch.org/whl/cpu', *torch)
    run(*pip, 'install', '-r', 'requirements-solo.txt' if solo else 'requirements.txt')
    run(*pip, 'check')
    run(shutil.which('npm'), 'ci', '--ignore-scripts', '--omit=dev', '--no-audit', '--no-fund')
    run(PYTHON, 'models/fetch.py', *(['--solo'] if solo else []))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for command in ('install', 'check'):
        sub = commands.add_parser(command)
        sub.add_argument('--solo', action='store_true', help='Skip band dependencies and separation test')
    start = commands.add_parser('start')
    start.add_argument('--port', type=int, default=8765, help='Use 0 for a free local port')
    args = parser.parse_args()
    os.chdir(ROOT)
    os.environ['PYTHONUTF8'] = '1'
    os.environ.pop('PYTHONPATH', None)
    if args.command == 'start' and not 0 <= args.port <= 65535:
        parser.error('--port must be between 0 and 65535')
    prerequisites(args.command == 'install', getattr(args, 'solo', False))
    if args.command == 'install':
        install(args.solo)
    if not PYTHON.is_file():
        raise SystemExit('Missing .venv. Run deploy.py install first.')
    if args.command == 'start':
        command = [str(PYTHON), 'run.py', '--port', str(args.port)]
        if os.name != 'nt':
            os.execv(command[0], command)
        run(*command)
    else:
        run(PYTHON, '-m', 'studio.check_install', *(['--solo'] if args.solo else []))


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(f'{Path(exc.cmd[0]).name} failed (exit {exc.returncode}). See the error above and README.md.')
    except KeyboardInterrupt:
        sys.exit(130)
