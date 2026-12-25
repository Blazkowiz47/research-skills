"""Use isolated helper processes against disposable registries, memories and fake tools."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / 'project-discovery/scripts/discover.py'


class Discovery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='discovery test ')
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.kb = self.base / 'knowledge'
        self.root = self.base / 'experiment'
        self.source = self.base / 'other checkout'
        self.bin = self.base / 'tools'
        self.bin.mkdir()
        self.root.mkdir()
        self.env = dict(os.environ, KB_ROOT=str(self.kb), KB_NODE_NAME='alias', PATH=str(self.bin))
        self.write('system/registry/nodes.yaml', dict(nodes={'here': dict(aliases=['alias']), 'away': {}}))
        self.write('system/registry/projects.yaml', dict(projects={
            'sample': dict(paths={'here': str(self.root)}, workstream='wiki/workstreams/sample/index.md'),
            'origin': dict(paths={'here': str(self.source)}, workstream='wiki/workstreams/origin/index.md'),
            'remote': dict(paths={'away': '/not-a-local-root'}, workstream='wiki/workstreams/remote/index.md')}))
        self.write('system/sync/status.yaml', dict(updated_at='2026-01-03'))
        self.write('system/sync/pending-ingestions.yaml', dict(pending=[]))
        for slug in ('sample', 'origin', 'remote'):
            self.write(f'wiki/workstreams/{slug}/index.md', '# Overview\n')
        self.write(self.source / 'memory/index.md', 'Historical note\n')
        self.write(self.source / 'memory/layout.json', dict(version=2, project='origin'))
        self.write(self.root / '.python-version', '3.11')
        self.write(self.root / 'pyproject.toml', '[project]\nrequires-python = ">=3.11,<3.12"\n')
        self.cfg = self.root / '.venv/pyvenv.cfg'
        self.write(self.cfg, 'version_info = 3.11.9\n')
        self.exe = self.cfg.parent / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        self.tool = self.bin / ('uv.exe' if os.name == 'nt' else 'uv')
        for target in self.exe, self.tool:
            self.write(target, '#!/bin/sh\ntouch executed\nexit 9\n')
            target.chmod(0o755)
        self.item = dict(name='DemoDataset', aliases=['video wrapper'], project='origin',
                         node='here', kind='dataset', date='2026-01-03',
                         evidence='wiki/workstreams/origin/runs.md', anchor='DemoDataset v1',
                         source='src/datasets/demo.py', assumptions='RGB', limits='Verify classes')
        self.write(self.item['evidence'], '# Runs\nDemoDataset v1 passed an example.\n')
        self.config = dict(version=1, nodes={'here': dict(bootstrap=['python3'], checked_on='2026-01-01')},
                           projects={'sample': {'here': dict(runner='uv', checked_on='2026-01-02',
                                                             evidence='AGENTS.md:1')}},
                           components=[self.item])
        self.write(self.root / 'AGENTS.md', 'Use plain uv run commands.')
        self.save()

    def save(self):
        self.write('system/registry/discovery.json', self.config)

    def write(self, target, value):
        path = self.kb / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value), encoding='utf-8')
        return path

    def cli(self, *args, code=0, script=SCRIPT):
        proc = subprocess.run([sys.executable, '-IB', str(script), *args, '--json'], cwd=self.root,
                              env=self.env, text=True, capture_output=True, timeout=12)
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        self.assertNotIn('Traceback', proc.stderr)
        return json.loads(proc.stderr if code == 2 else proc.stdout)

    def snapshot(self):
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.base.rglob('*') if p.is_file()}

    def test_runtime_no_python_on_path_and_plain_runner(self):
        self.write(self.root / '.env', 'SENTINEL=private')
        self.write(self.root / 'sitecustomize.py', "open('executed', 'w')")
        before = self.snapshot()
        r = self.cli('runtime', '--input', 'AGENTS.md')
        self.assertEqual(r['node'], 'here')
        self.assertEqual(r['slug'], 'sample')
        self.assertEqual(r['prefix'], ['uv', 'run', 'python'])
        self.assertEqual(r['environment']['version'], '3.11.9')
        self.assertEqual(r['environment']['executable'], str(self.exe))
        self.assertTrue(self.tool.samefile(r['tools']['uv']))
        self.assertEqual(r['inputs']['AGENTS.md'], str(self.root / 'AGENTS.md'))
        self.assertNotIn('SENTINEL', str(r))
        self.assertEqual(before, self.snapshot())

    def test_missing_tool_and_input_once(self):
        self.tool.unlink()
        r = self.cli('runtime', '--tool', 'missing', '--input', 'protocol.pdf', code=1)
        self.assertIsNone(r['prefix'])
        self.assertIsNone(r['tools']['uv'])
        self.assertIsNone(r['inputs']['protocol.pdf'])
        self.cli('runtime', '--tool', '../run', code=2)
        self.cli('runtime', '--input', '../file', code=2)

    def test_runtime_pin_mismatch_incomplete_and_invalid_metadata(self):
        self.write(self.cfg, 'version = 3.12.1\n')
        r = self.cli('runtime', code=1)
        self.assertIsNone(r['prefix'])
        self.assertIn('requires-python', str(r['warnings']))
        self.write(self.cfg, 'version = 3.11.1\n')
        self.write(self.root / '.python-version', '3.11.2')
        self.assertIn('differs', str(self.cli('runtime', code=1)))
        self.write(self.root / '.python-version', '3.11')
        self.exe.unlink()
        self.assertIn('incomplete', str(self.cli('runtime', code=1)))
        shutil.rmtree(self.cfg.parent)
        self.assertIn('missing', str(self.cli('runtime', code=1)))
        self.write(self.root / 'pyproject.toml', 'invalid toml')
        self.assertIsNone(self.cli('runtime', code=1)['prefix'])

    def test_packet_invalidation(self):
        token = self.cli('runtime')['fingerprint']
        self.cli('runtime', '--expect', token)
        self.write(self.root / 'AGENTS.md', 'New project instructions')
        self.assertIn('changed', str(self.cli('runtime', '--expect', token, code=1)))
        token = self.cli('runtime')['fingerprint']
        self.write(self.cfg, 'version_info = 3.11.12')
        self.cli('runtime', '--expect', token, code=1)

    def test_no_kb_or_ambiguous_node(self):
        self.write('system/registry/nodes.yaml', dict(nodes={'here': dict(aliases=['alias']),
                                                             'away': dict(aliases=['alias'])}))
        self.cli('find', 'demo', code=2)
        self.assertIsNone(self.cli('runtime')['node'])
        self.env.pop('KB_ROOT')
        self.assertEqual(self.cli('runtime')['prefix'], [str(self.exe)])
        self.cli('find', 'anything', code=2)

    def test_catalog_anchor_alias_and_no_source_reads(self):
        self.write(self.source / self.item['source'], 'PrivateSentinel')
        self.write(self.source / 'memory/integrations/peer.md', 'PrivateSentinel')
        self.write(self.source / 'memory/active/here/journal.md', 'PrivateSentinel')
        self.write(self.source / 'memory/tasks/secret.md', 'PrivateSentinel')
        before = self.snapshot()
        for query in ('video-wrapper', 'demo_dataset', 'DemoDataset'):
            found = self.cli('find', query)
            result, = found['matches']
            self.assertEqual(result['name'], 'DemoDataset')
            self.assertEqual(found['files_read'], 1)
            self.assertEqual(result['line'], 2)
            self.assertEqual(result['origin'], 'KB summary')
        self.cli('find', 'PrivateSentinel', code=1)
        self.assertEqual(before, self.snapshot())
        self.write(self.item['evidence'], 'Another version')
        self.assertIn('missing anchor', str(self.cli('find', 'video wrapper', code=1)))

    def test_local_priority_and_busy_memory(self):
        self.item.update(local_note='memory/history/2026-01-03-here/journal.md', local_anchor='approved')
        self.save()
        self.write(self.source / self.item['local_note'], 'approved example')
        hit = self.cli('find', 'demo dataset')['matches'][0]
        self.assertEqual(hit['origin'], 'local memory')
        (self.source / 'memory/.write-lock').mkdir()
        r = self.cli('find', 'demo dataset')
        self.assertEqual(r['matches'][0]['origin'], 'KB summary')
        self.assertIn('busy', str(r['unavailable']))

    def test_fallback_non_dl_from_registered_summary(self):
        self.write(self.source / 'memory/references/protocol.md', 'Wavelet decoder secret credentials in this note')
        r = self.cli('find', 'wavelet-decoder', '--from-project', 'origin')
        self.assertEqual(r['matches'][0]['origin'], 'local memory')
        self.assertNotIn('credentials', str(r))
        self.cli('find', 'wavelet', '--from-project', 'other', code=2)
        self.cli('find', 'wavelet', '--from-project', 'remote', code=1)

    def test_staged_belongs_to_selected_project_and_pending_visible(self):
        self.item.update(project='remote', node='away',
                         evidence='system/sync/device-ingestions/away/2026-01-03.md')
        self.save()
        self.write('system/sync/pending-ingestions.yaml', dict(pending=[dict(project='remote')]))
        self.write(self.item['evidence'], '## origin\nDemoDataset v1\n')
        self.cli('find', 'video wrapper', code=1)
        self.write(self.item['evidence'], '## remote\nDemoDataset v1\n')
        r = self.cli('find', 'video wrapper')
        self.assertIn('pending', str(r['warnings']))
        self.assertEqual(r['matches'][0]['origin'], 'staged')
        self.assertEqual(r['matches'][0]['registered_root'], '/not-a-local-root')

    def test_bad_pointers_are_not_opened(self):
        for rel in ('../secret.md', 'wiki/workstreams/sample/runs.md', 'memory/integrations/link.md',
                    'memory/../.env', 'src/project.py', 'memory/tasks/demo.md'):
            self.item['evidence'] = rel
            self.save()
            self.assertIn('Invalid catalog', str(self.cli('find', 'video wrapper', code=1)))

    @unittest.skipIf(os.name == 'nt', 'Symlinks may require elevated rights')
    def test_external_link_and_oversized_note(self):
        note = self.source / 'memory/index.md'
        note.unlink()
        note.symlink_to(self.write(self.base / 'outside', 'privateExample'))
        self.write(self.source / 'memory/references/large.md', 'privateExample' * 40000)
        r = self.cli('find', 'privateExample', code=1)
        self.assertIn('skipped', str(r['unavailable']))
        (self.root / '.python-version').unlink()
        (self.root / '.python-version').symlink_to(note)
        self.assertIsNone(self.cli('runtime', code=1)['prefix'])

    def test_uv_project_without_recipe_requires_review(self):
        self.write(self.root / 'uv.lock', 'old lock')
        self.env.pop('KB_ROOT')
        self.assertIsNone(self.cli('runtime', code=1)['prefix'])

    def test_changed_project_rules_invalidate_recorded_recipe(self):
        self.config['projects']['sample']['here']['anchor'] = 'Use plain uv run'
        self.save()
        self.cli('runtime')
        self.write(self.root / 'AGENTS.md', 'Different instructions')
        self.assertIsNone(self.cli('runtime', code=1)['prefix'])

    def test_tool_selection_is_independent_of_project_fingerprint(self):
        self.write(self.root / 'pyproject.toml', '[project]\nrequires-python = "==3.11.*"\n')
        token = self.cli('runtime')['fingerprint']
        result = self.cli('runtime', '--input', 'absent.pdf', '--tool', 'absent', '--expect', token, code=1)
        self.assertEqual(result['fingerprint'], token)
        self.assertEqual(result['prefix'], ['uv', 'run', 'python'])

    def test_token_boundary_partial_and_strong_matches(self):
        self.write('wiki/workstreams/sample/index.md', 'Unrelated activity')
        self.cli('find', 'ViT', code=1)
        self.write('wiki/workstreams/sample/index.md', 'A ViT backbone and a video wrapper recipe')
        self.assertEqual(self.cli('find', 'ViT')['matches'][0]['project'], 'sample')
        r = self.cli('find', 'video wrapper recipe')
        self.assertEqual(r['matches'][0]['project'], 'sample')
        self.assertEqual(r['matches'][1]['match'], 'partial')

    def test_complementary_catalog_hits_avoid_fallback_search(self):
        self.config['components'].append(dict(self.item, name='Crop recipe', aliases=['augmentation recipe']))
        self.save()
        r = self.cli('find', 'video wrapper and augmentation recipe')
        self.assertEqual(r['files_read'], 1)
        self.assertEqual({item['name'] for item in r['matches']}, {'Crop recipe', 'DemoDataset'})

    def test_bad_pointer_does_not_hide_good_pointer(self):
        self.config['components'].insert(0, {'name': 'bad'})
        self.save()
        r = self.cli('find', 'video wrapper')
        self.assertIn('Invalid catalog', str(r['unavailable']))
        self.assertEqual(r['matches'][0]['name'], 'DemoDataset')

    def test_unquoted_yaml_timestamp(self):
        yaml = subprocess.run([sys.executable, '-IB', '-c', 'import yaml'], capture_output=True)
        if yaml.returncode:
            self.skipTest('Host lacks PyYAML')
        self.write('system/sync/status.yaml', 'updated_at: 2026-01-03T12:00:00+00:00\n')
        self.assertIn('2026-01-03', self.cli('find', 'demo')['sync_at'])

    def test_both_agents_can_use_installed_copy(self):
        command = ['cmd', '/c', str(REPO / 'install.bat')] if os.name == 'nt' else ['bash', str(REPO / 'install.sh')]
        install_env = dict(os.environ, CODEX_HOME=str(self.base / 'codex'), CLAUDE_HOME=str(self.base / 'claude'))
        subprocess.run([*command, '--target', 'both', '--method', 'copy', '--skill', 'project-discovery'],
                       cwd=self.base, env=install_env, capture_output=True, check=True)
        for side in ('codex', 'claude'):
            path = self.base / side / 'skills/project-discovery/scripts/discover.py'
            self.assertEqual(self.cli('runtime', script=path)['slug'], 'sample')
            self.assertEqual(self.cli('find', 'video wrapper', script=path)['matches'][0]['name'], 'DemoDataset')


if __name__ == '__main__':
    unittest.main()
