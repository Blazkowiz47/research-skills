"""Rank curated pointers, then bounded local and synchronized Markdown evidence."""
from datetime import date
from pathlib import Path
import re
from collections import Counter

from discovery_kb import Invalid, document, require, safe_file


def normalize(text):
    return ''.join(ch for ch in text.casefold() if ch.isalnum())


def score(terms, text):
    value = normalize(text)
    if not value:
        return 0
    query = ''.join(terms)
    if value == query:
        return 120
    short = any(len(term) < 4 for term in terms)
    words = set()
    if short:
        split = re.sub(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])', ' ', text)
        words = set(re.findall(r'[^\W_]+', split.casefold() + ' ' + text.casefold()))
    if query in value and (len(query) >= 4 or query in words):
        return 100
    covered = sum(term in (words if len(term) < 4 else value) for term in terms)
    return 80 * covered // len(terms) if covered >= 2 and covered * 2 >= len(terms) else 0


class Evidence:
    """Do not walk project trees or open paths mentioned by the search results."""
    def __init__(self):
        self.cache = {}
        self.gaps = set()
        self.remaining = 6 * 1024 * 1024

    def read(self, root, rel, required=False):
        path = root / rel
        if path not in self.cache:
            if len(self.cache) >= 256 or self.remaining <= 0:
                self.gaps.add('read budget reached')
                return None
            try:
                value = safe_file(root, rel, min(384 * 1024, self.remaining))
            except Invalid:
                value = None
                self.gaps.add(f'{root.name}/{rel} skipped')
            if value:
                self.remaining -= len(value.encode())
            self.cache[path] = value
        if required and not self.cache[path]:
            self.gaps.add(f'{root.name}/{rel} missing')
        return self.cache[path]


def memory_root(kb, slug, evidence):
    project = kb.local(slug)
    if project is None:
        return None
    root = project / 'memory'
    try:
        if root.resolve() != root or not root.is_dir():
            evidence.gaps.add(slug + ' local memory unavailable')
            return None
        if any(root.glob('.rollover-*')) or any(root.glob('.next-*')) or (root / '.write-lock').exists():
            evidence.gaps.add(slug + ' memory busy')
            return None
        marker = root / 'layout.json'
        if marker.exists() or marker.is_symlink():
            layout = document(root, 'layout.json')
            if layout.get('project') != slug or layout.get('version') != 2:
                raise Invalid('Wrong memory identity')
        elif (root / 'active').exists() or (root / 'history').exists():
            raise Invalid('Missing memory marker')
    except (Invalid, RuntimeError, OSError):
        evidence.gaps.add(slug + ' memory requires review')
        return None
    return root


def notes(root, node):
    yield 'index.md'
    yield f'active/{node}/index.md'
    yield 'references/index.md'
    refs = root / 'references'
    if refs.is_dir() and refs.resolve() == refs:
        for path in sorted(refs.glob('*.md'))[:24]:
            if path.name != 'index.md':
                yield 'references/' + path.name
    for name in ('learnings.md', 'decisions.md', 'runs.md'):
        yield name


def catalog_match(kb, item, local, evidence):
    slug = item['project']
    rel = item['evidence']
    node = item['node']
    if local and node == kb.node and item.get('local_note'):
        primary = dict(item, evidence=item['local_note'], anchor=item['local_anchor'])
        primary.pop('local_note')
        require(primary['evidence'].startswith('memory/'), 'Expected local memory evidence')
        match = catalog_match(kb, primary, local, evidence)
        if match:
            return match
    require(node in kb.projects[slug]['paths'] and node in kb.nodes, 'Unregistered component node')
    date.fromisoformat(item['date'])
    anchor = item['anchor']
    require(isinstance(anchor, str) and anchor.strip(), 'Missing component evidence anchor')
    if rel.startswith('memory/'):
        if node != kb.node or not local:
            evidence.gaps.add(f"{slug} local evidence unavailable on this node")
            return None
        relative = rel[len('memory/'):]
        require(re.fullmatch(r'(?:index|learnings|decisions|runs|references/[\w.-]+|'
                             r'history/\d{4}-\d{2}-\d{2}-' + node + r'/journal)\.md', relative),
                'Unsupported memory pointer')
        root, origin = local, 'local memory'
    elif re.fullmatch(rf'wiki/workstreams/{slug}/(index|learnings|decisions|runs|logs)\.md', rel):
        root, relative, origin = kb.root, rel, 'KB summary'
    else:
        require(re.fullmatch(rf'system/sync/device-ingestions/{node}/\d{{4}}-\d{{2}}-\d{{2}}\.md', rel),
                'Unsupported KB pointer')
        root, relative, origin = kb.root, rel, 'staged'
    data = evidence.read(root, relative, required=True)
    section = None
    for line, value in enumerate((data or '').splitlines(), 1):
        if value.startswith('## '):
            section = value[3:].strip()
        if anchor in value and (origin != 'staged' or section == slug):
            return dict(name=item['name'], kind=item['kind'], project=slug, date=item['date'],
                        evidence=str(root / relative), line=line, origin=origin, source_node=node,
                        source=item.get('source'), revision=item.get('revision'),
                        assumptions=item['assumptions'], limits=item['limits'])
    evidence.gaps.add(f"{slug} missing anchor for {item['name']}")
    return None


def note_match(evidence, root, relative, slug, origin, terms):
    data = evidence.read(root, relative, required=relative.endswith('/index.md') and origin == 'KB summary')
    if not data:
        return None
    best, found = 0, None
    for line, text in enumerate(data.splitlines(), 1):
        if len(text) > 4096 or '<!--' in text:
            continue
        rank = score(terms, text)
        if rank > best:
            stamp = re.search(r'\b\d{4}-\d{2}-\d{2}\b', text)
            best = rank
            # Never echo arbitrary lines, commands, URLs, or data paths from memory.
            found = (rank, dict(name=Path(relative).name, project=slug, kind='text match',
                                evidence=str(root / relative), line=line, origin=origin,
                                date=stamp[0] if stamp else None,
                                limits='Inspect this note for the actual implementation and its limits.'))
    return found


def search(report, args, kb):
    terms = [term for term in re.findall(r'[^\W_]+', args.query.casefold())
             if term not in {'and', 'for', 'the', 'a', 'or', 'with', 'in'}]
    require(terms and len(args.query) <= 160 and len(terms) <= 16, 'Use a short component name or keywords')
    slugs = sorted(kb.projects)
    if args.from_project:
        require(args.from_project in slugs, 'Unknown registered source project')
        slugs = [args.from_project]
    require(len(slugs) <= 128, 'Limit search with --from-project')
    warnings = report['warnings']
    try:
        sync = document(kb.root, 'system/sync/status.yaml')
        pending = document(kb.root, 'system/sync/pending-ingestions.yaml')
        outstanding = {p['project'] for p in pending['pending']}
        if not sync.get('updated_at'):
            warnings.append('KB snapshot date unknown. Verify freshness before reuse.')
    except (Invalid, KeyError, TypeError):
        sync, outstanding = {}, set()
        warnings.append('KB freshness or pending state unavailable. Verify before reuse.')
    evidence = Evidence()
    roots = {}
    ranked = []
    # Match compound requests against a project's complementary pointers as a group.
    groups = [re.findall(r'[^\W_]+', part) for part in
              re.split(r'\band\b|[+&,]', args.query.casefold()) if part.strip()]
    groups = [part for part in groups if part]
    coverage = {}
    pointers = kb.config.get('components', [])
    require(isinstance(pointers, list) and len(pointers) <= 512, 'Invalid component catalog')
    for index, item in enumerate(pointers):
        try:
            slug = item['project']
            require(slug in kb.projects, 'Unregistered component project')
            if slug not in slugs:
                continue
            labels = [item['name'], *item.get('aliases', [])]
            searchable = labels + [' '.join(labels + [item['kind']])]
            rank = max(score(terms, value) for value in searchable)
            parts = {i for i, group in enumerate(groups) if any(score(group, text) >= 80 for text in searchable)}
            if rank or (len(groups) > 1 and parts):
                if slug not in roots:
                    roots[slug] = memory_root(kb, slug, evidence)
                match = catalog_match(kb, item, roots[slug], evidence)
                if match:
                    match['match'] = 'strong' if rank >= 80 else 'partial'
                    coverage.setdefault(slug, set()).update(parts)
                    ranked.append((rank + (150 if rank >= 80 else 0), match))
        except (ValueError, KeyError, TypeError, AttributeError):
            evidence.gaps.add(f'Invalid catalog entry {index + 1}')
    scope = 'catalog'
    if len(groups) > 1:
        for i, (rank, hit) in enumerate(ranked):
            if rank < 150 and len(coverage[hit['project']]) == len(groups):
                hit['match'] = 'combined'
                ranked[i] = (rank + 150, hit)
    if not args.include_notes and any(rank >= 150 for rank, _ in ranked):
        ranked = [pair for pair in ranked if pair[0] >= 150]
    else:
        scope += ', local summaries and KB workstreams'
        for slug in slugs:
            if slug not in roots:
                roots[slug] = memory_root(kb, slug, evidence)
            local = roots[slug]
            hits = []
            if local:
                for rel in notes(local, kb.node):
                    hit = note_match(evidence, local, rel, slug, 'local memory', terms)
                    if hit:
                        hits.append(hit)
            if not hits:
                for filename in ('index', 'runs', 'learnings', 'decisions'):
                    rel = f'wiki/workstreams/{slug}/{filename}.md'
                    hit = note_match(evidence, kb.root, rel, slug, 'KB summary', terms)
                    if hit:
                        hits.append(hit)
            if hits:
                ranked.append(max(hits, key=lambda hit: hit[0]))
    # On tied partial matches, prefer a project satisfying several parts of a request.
    counts = Counter(hit['project'] for rank, hit in ranked if rank >= 150)
    ranked.sort(key=lambda item: (-item[0], item[1]['origin'] != 'local memory',
                                  -counts[item[1]['project']], item[1]['project']))
    results = []
    seen = set()
    for _, hit in ranked:
        key = (hit['project'], hit['name'], hit['evidence'], hit['line'])
        if key in seen:
            continue
        seen.add(key)
        slug = hit['project']
        source_node = hit.get('source_node')
        if source_node:
            hit['registered_root'] = kb.projects[slug]['paths'][source_node]
        if source_node and source_node != kb.node:
            hit['availability'] = f'Recorded on {source_node}. Verify the destination checkout separately.'
        elif roots.get(slug):
            hit['availability'] = f'Local memory available on {kb.node}'
        else:
            hit['availability'] = 'Registered on ' + ', '.join(sorted(kb.projects[slug]['paths']))
        if slug in outstanding:
            warnings.append(f'{slug} has pending ingestion. Check the primary record.')
        results.append(hit)
        if len(results) == args.limit:
            break
    if not results:
        warnings.append('No match in the selected evidence. Coverage is bounded.')
    if evidence.gaps:
        warnings.append('Some evidence was unavailable or skipped.')
    report.update(status='matches' if results else 'no_match', matches=results,
                  scope=f'{scope} ({len(slugs)} registered projects)', sync_at=str(sync['updated_at']) if sync.get('updated_at') else None,
                  unavailable=sorted(evidence.gaps), files_read=sum(x is not None for x in evidence.cache.values()))
