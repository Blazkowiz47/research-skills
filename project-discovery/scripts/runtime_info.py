"""Build a worker's runtime description from local metadata, without starting a subprocess."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys

from discovery_kb import Invalid, require, safe_file


def file_id(path):
    try:
        s = path.stat()
        return [str(path.resolve()), s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns]
    except (OSError, RuntimeError):
        return None


def compatible(version, constraints):
    """Return unknown for anything beyond simple numeric Python version bounds."""
    if not constraints:
        return True
    if not version or not re.fullmatch(r'\d+\.\d+(?:\.\d+)?', version):
        return None

    def parts(text):
        numbers = list(map(int, text.split('.')))
        return tuple(numbers + [0] * (3 - len(numbers)))
    actual = parts(version)
    for item in constraints.split(','):
        wildcard = re.fullmatch(r'\s*(==|!=)\s*(\d+(?:\.\d+)?)\.\*\s*', item)
        if wildcard:
            same = version == wildcard[2] or version.startswith(wildcard[2] + '.')
            if same != (wildcard[1] == '=='):
                return False
            continue
        match = re.fullmatch(r'\s*(>=|<=|==|!=|>|<)\s*(\d+(?:\.\d+){0,2})\s*', item)
        if not match:
            return None
        value = parts(match[2])
        if not {'>=': actual >= value, '<=': actual <= value, '==': actual == value,
                '!=': actual != value, '>': actual > value, '<': actual < value}[match[1]]:
            return False
    return True


def project_bounds(text):
    if not text:
        return None
    try:
        import tomllib
    except ImportError:
        try:
            import tomli as tomllib
        except ImportError as exc:
            raise Invalid('Reading pyproject.toml needs Python 3.11+ or tomli') from exc
    try:
        bounds = tomllib.loads(text).get('project', {}).get('requires-python')
    except (ValueError, AttributeError) as exc:
        raise Invalid('Cannot interpret pyproject.toml') from exc
    require(bounds is None or isinstance(bounds, str) and len(bounds) <= 128
            and bounds.isprintable(), 'Unexpected requires-python')
    return bounds


def inspect_runtime(report, args, kb):
    root = args.project.expanduser().resolve()
    require(root.is_dir(), 'Select an existing project directory')
    slug = kb.identify(root) if kb else None
    settings = kb.config if kb else {}
    host = dict(executable=sys.executable, version='.'.join(map(str, sys.version_info[:3])))
    node = settings.get('nodes', {}).get(report['node'], {})
    if node:
        host.update(bootstrap=node['bootstrap'], recorded_on=node['checked_on'])
    profile = settings.get('projects', {}).get(slug, {}).get(report['node'], {})
    warnings = report['warnings']
    problems = []
    gaps = []
    identities = {}
    # Compare metadata on explicit recheck. Never open .env, code, package contents or lockfiles.
    identities['uv.lock'] = file_id(root / 'uv.lock')

    def read(name):
        try:
            data = safe_file(root, name)
            identities[name] = hashlib.sha256(data.encode()).hexdigest() if data is not None else None
            return data
        except Invalid as exc:
            problems.append(str(exc))
            return None
    instructions = {name: read(name) for name in ('AGENTS.md', 'CLAUDE.md')}
    pin = (read('.python-version') or '').strip() or None
    if pin and not re.fullmatch(r'\d+\.\d+(?:\.\d+)?', pin):
        problems.append('Review the nonnumeric or multiple Python pins in .python-version')
        pin = None
    bounds = None
    try:
        bounds = project_bounds(read('pyproject.toml'))
    except Invalid as exc:
        problems.append(str(exc))
    cfg = read('.venv/pyvenv.cfg')
    exe = root / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    identities['venv_python'] = file_id(exe)
    env = None
    managed = (root / '.venv').exists() or (root / '.venv').is_symlink()
    if managed:
        match = re.search(r'(?m)^version(?:_info)?\s*=\s*(\d+\.\d+(?:\.\d+)?)\s*$', cfg or '')
        env = {'executable': str(exe), 'version': match[1] if match else None}
        if not (cfg and exe.is_file() and os.access(exe, os.X_OK)):
            problems.append('Project environment is incomplete or unavailable')
        if not match:
            problems.append('Project interpreter version is unknown')
    runner = profile.get('runner') or ('venv' if managed else 'host')
    basis = profile.get('evidence') or ('existing .venv' if managed else 'current helper interpreter')
    if not profile and (identities['uv.lock'] or (cfg and re.search(r'(?m)^uv\s*=', cfg))):
        problems.append('Unverified uv runner. Check project instructions before choosing a command.')
    if runner == 'host':
        identities['host'] = file_id(Path(sys.executable))
    if profile:
        if profile.get('anchor'):
            filename = profile['evidence'].split(':')[0]
            require(filename in ('AGENTS.md', 'CLAUDE.md', 'README.md'), 'Invalid runner evidence')
            text = instructions[filename] if filename in instructions else read(filename)
            if profile['anchor'] not in (text or ''):
                problems.append('Recorded launch rule changed. Check current project instructions.')
        basis += f" · recorded {profile['checked_on']}"
    require(runner in ('uv', 'uv-no-sync', 'venv', 'host'), 'Unknown registered runner')
    if runner == 'host' and not profile and (identities['uv.lock'] or pin or bounds):
        problems.append('No verified project environment. Check project runtime instructions.')
    if runner != 'host' and not env:
        problems.append('Project .venv is missing. Do not provision it during discovery.')
    version = host['version'] if runner == 'host' else (env or {}).get('version')
    if pin and version and tuple(version.split('.')[:len(pin.split('.'))]) != tuple(pin.split('.')):
        problems.append('Interpreter metadata differs from .python-version')
    match = compatible(version, bounds)
    if match is None:
        gaps.append('Check requires-python manually')
    elif not match:
        problems.append('Python violates requires-python')
    tools = {}
    requested = set(args.tool)
    if runner.startswith('uv') or identities['uv.lock']:
        requested.add('uv')
    for name in sorted(requested):
        found = shutil.which(name)
        if found and (not Path(found).is_absolute() or 'windowsapps' in Path(found).parts[-2].lower()):
            found = None
        tools[name] = found
        if name == 'uv' and runner.startswith('uv'):
            identities['uv'] = file_id(Path(found)) if found else None
            if not found:
                problems.append('uv unavailable on PATH')
        elif not found and name in args.tool:
            gaps.append(f'{name} unavailable on PATH')
    inputs = {}
    for arg in args.input:
        path = Path(arg)
        require(not path.anchor and '..' not in path.parts and path.parts, 'Use project-relative inputs')
        target = root / path
        require(target.resolve().is_relative_to(root), 'Input escapes selected checkout')
        inputs[arg] = str(target) if target.is_file() else None
        if not inputs[arg]:
            gaps.append(f'Missing input {arg}. Resolve once before assigning workers.')
    prefix = {'uv': ['uv', 'run', 'python'], 'uv-no-sync': ['uv', 'run', '--no-sync', 'python'],
              'venv': [str(exe)], 'host': [sys.executable]}[runner]
    binding = [str(root), report['node'], slug, profile, pin, bounds, env, identities]
    fingerprint = hashlib.sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest()[:20]
    if args.expect and args.expect != fingerprint:
        problems.append('Runtime fingerprint changed. Refresh the worker instructions.')
    warnings.extend(problems + gaps)
    report.update(status='review' if problems or gaps else 'observed', project=str(root), slug=slug,
                  host=host, environment=env, pin=pin, requires_python=bounds, tools=tools,
                  runner=runner, basis=basis, prefix=None if problems else prefix,
                  inputs=inputs, fingerprint=fingerprint)
