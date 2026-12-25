"""Read the existing node and project registries. No checkout or home-directory discovery."""
import json
from pathlib import Path
import re
import stat


class Invalid(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise Invalid(reason)


def safe_file(root, relative, limit=256 * 1024):
    """Only ordinary files below the named root. Never follow linked memory subtrees."""
    relative = Path(relative)
    require(not relative.anchor and '..' not in relative.parts, 'Invalid relative evidence path')
    path = root / relative
    try:
        if path.resolve(strict=False) != path or root.is_symlink():
            raise Invalid(f'Linked or redirected evidence at {relative}')
        info = path.stat()
        require(stat.S_ISREG(info.st_mode), f'Expected a regular file at {relative}')
        require(info.st_size <= limit, f'Oversized file at {relative}')
        with path.open('rb') as handle:
            data = handle.read(limit + 1)
        require(len(data) == info.st_size and path.stat().st_mtime_ns == info.st_mtime_ns,
                f'Evidence changed at {relative}')
        return data.decode('utf-8-sig')
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError, RuntimeError) as exc:
        raise Invalid(f'Unreadable file at {relative}') from exc


def document(root, relative, optional=False):
    text = safe_file(root, relative)
    if text is None and optional:
        return {}
    require(text is not None, f'Missing {relative}')
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        require(str(relative).endswith('.yaml'), f'Invalid JSON at {relative}')
        try:
            import yaml
        except ImportError as exc:
            raise Invalid('Use an existing trusted Python with PyYAML to read KB registries') from exc
        try:
            value = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise Invalid(f'Invalid registry at {relative}') from exc
    require(isinstance(value, dict), f'Expected a mapping at {relative}')
    return value


class Registry:
    def __init__(self, root, identity):
        require(root and Path(root).is_absolute(), 'Set KB_ROOT to an absolute KB checkout')
        self.root = Path(root).resolve()
        streams = self.root / 'wiki/workstreams'
        require(streams.is_dir() and streams.resolve() == streams, 'Missing or linked KB workstreams')
        self.nodes = document(self.root, 'system/registry/nodes.yaml').get('nodes')
        self.projects = document(self.root, 'system/registry/projects.yaml').get('projects')
        for group in (self.nodes, self.projects):
            require(isinstance(group, dict) and all(
                isinstance(k, str) and re.fullmatch(r'[a-z0-9][a-z0-9-]*', k)
                and isinstance(v, dict) for k, v in group.items()), 'Invalid KB registry')
        names = [key for key, entry in self.nodes.items()
                 if identity == key or (isinstance(entry.get('aliases'), list)
                                        and identity in entry['aliases'])]
        require(identity and len(names) == 1, 'Set KB_NODE_NAME to one unambiguous registered node')
        self.node = names[0]
        for key, entry in self.projects.items():
            require(entry.get('workstream') == f'wiki/workstreams/{key}/index.md'
                    and isinstance(entry.get('paths'), dict), f'Invalid project registration for {key}')
        self.config = document(self.root, 'system/registry/discovery.json', optional=True)
        require(not self.config or self.config.get('version') == 1, 'Unknown discovery registry version')

    def local(self, key):
        path = self.projects[key]['paths'].get(self.node)
        if not path:
            return None
        require(isinstance(path, str) and Path(path).is_absolute() and '..' not in Path(path).parts,
                f'Invalid registered local root for {key}')
        return Path(path)

    def identify(self, project):
        # Compare the caller's canonical path without inspecting unrelated checkouts.
        matches = [key for key in self.projects if self.local(key) == project]
        require(len(matches) <= 1, 'Ambiguous registered project root')
        return matches[0] if matches else None
