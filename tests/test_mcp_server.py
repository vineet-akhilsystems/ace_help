import httpx
from backend import mcp_server as ms


def test_tools_report_backend_down(monkeypatch, tmp_path):
    monkeypatch.setattr(ms, 'PORT_FILE', tmp_path / 'port.json')
    assert ms.get_day_context('2026-10-26') == {'error': 'ACE assistant is not running. Start it with start.ps1.'}
    assert ms.submit_draft('2026-10-26', [])['error'].startswith('ACE assistant is not running')


def test_submit_returns_errors_not_exception(monkeypatch):
    def fake(method, path, **kwargs):
        return httpx.Response(422, json={'detail': ['Task 1: too short']}, request=httpx.Request(method, 'http://x' + path))
    monkeypatch.setattr(ms, '_request', fake)
    monkeypatch.setattr(ms, '_event', lambda message: None)
    assert ms.submit_draft('2026-10-26', [{'description': 'x', 'evidence': 'y'}]) == {
        'ok': False, 'errors': ['Task 1: too short']}


def test_read_file_refuses_outside_root(monkeypatch, tmp_path):
    root = tmp_path / 'root'
    root.mkdir()
    (tmp_path / 'secret.txt').write_text('outside', encoding='utf-8')
    monkeypatch.setattr(ms, 'scan_roots', lambda: [root.resolve()])
    monkeypatch.setattr(ms, '_event', lambda message: None)
    result = ms.read_file(str(tmp_path / 'secret.txt'))
    assert 'outside the allowed folder' in result['error']


def test_read_file_opens_antigravity_saved_output(monkeypatch, tmp_path):
    # Antigravity saves a large get_day_context result to its own folder and can only read it back through us.
    brain = tmp_path / 'brain'
    saved = brain / 'abc' / '.system_generated' / 'steps' / '6' / 'output.txt'
    saved.parent.mkdir(parents=True)
    saved.write_text('{"date": "2026-11-20"}', encoding='utf-8')
    (brain / 'abc' / 'other.txt').write_text('not a tool output', encoding='utf-8')
    root = tmp_path / 'root'
    root.mkdir()
    monkeypatch.setattr(ms, 'AGY_BRAIN', brain)
    monkeypatch.setattr(ms, 'scan_roots', lambda: [root.resolve()])
    monkeypatch.setattr(ms, '_event', lambda message: None)
    monkeypatch.setattr(ms, '_reads', 0)
    assert ms.read_file(str(saved))['text'] == '{"date": "2026-11-20"}'
    assert ms._reads == 0  # reading the day context back does not use the read budget
    assert 'outside the allowed folder' in ms.read_file(str(brain / 'abc' / 'other.txt'))['error']


def test_saved_output_is_read_in_small_pieces(monkeypatch, tmp_path):
    # Antigravity saves any large tool result to a file, so a 45,000-character read would be saved again: page it.
    brain = tmp_path / 'brain'
    saved = brain / 'abc' / '.system_generated' / 'steps' / '5' / 'output.txt'
    saved.parent.mkdir(parents=True)
    text = ''.join(f'line {i:05d}\n' for i in range(4000))  # 44,000 characters
    saved.write_text(text, encoding='utf-8')
    events = []
    monkeypatch.setattr(ms, 'AGY_BRAIN', brain)
    monkeypatch.setattr(ms, '_event', events.append)
    pieces, offset = [], 0
    while offset is not None:
        result = ms.read_file(str(saved), offset)
        assert len(result['text']) <= ms.SAVED_PIECE
        pieces.append(result['text'])
        offset = result['nextOffset']
    assert ''.join(pieces) == text
    assert len(set(events)) == len(events) == len(pieces)  # each piece is a distinct step, never a "loop"


def test_prompt_contains_date():
    text = ms.fill_ace_day('2026-10-26')
    assert '2026-10-26' in text and 'submit_draft' in text and not text.startswith('---')


def test_identical_reads_do_not_repeat_io(monkeypatch):
    calls = []
    monkeypatch.setattr(ms, '_event', lambda message: None)
    monkeypatch.setattr(ms, '_reads', 0)
    monkeypatch.setattr(ms, '_read_results', {})

    def read(path):
        calls.append(path)
        return {'text': path}

    assert ms._read('Reading a', read, 'a') == {'text': 'a'}
    assert ms._read('Reading a', read, 'a') == {'text': 'a'}
    assert ms._read('Reading b', read, 'b') == {'text': 'b'}
    assert calls == ['a', 'b']
    assert ms._reads == 3  # Repetitions still consume the finite budget.


def test_ticket_cache_keeps_different_tickets_separate(monkeypatch):
    monkeypatch.setattr(ms, '_event', lambda message: None)
    monkeypatch.setattr(ms, '_reads', 0)
    monkeypatch.setattr(ms, '_read_results', {})
    calls = []

    def request(method, path, **kwargs):
        calls.append(path)
        return httpx.Response(200, json={'ticket': path.rsplit('/', 1)[-1]})

    monkeypatch.setattr(ms, '_request', request)
    assert ms.get_ticket('ASPL-172905')['ticket'] == 'ASPL-172905'
    assert ms.get_ticket('ASPL-172906')['ticket'] == 'ASPL-172906'
    ms.get_ticket('ASPL-172905')
    assert len(calls) == 2


def test_context_carries_skill_instructions(monkeypatch):
    def fake(method, path, **kwargs):
        return httpx.Response(200, json={'date': '2026-10-26'}, request=httpx.Request(method, 'http://x' + path))
    monkeypatch.setattr(ms, '_request', fake)
    monkeypatch.setattr(ms, '_event', lambda message: None)
    context = ms.get_day_context('2026-10-26')
    assert context['date'] == '2026-10-26' and 'submit_draft' in context['instructions']
    assert not context['instructions'].startswith('---')


def test_read_budget_forces_writing(monkeypatch, tmp_path):
    root = tmp_path / 'root'
    root.mkdir()
    (root / 'a.md').write_text('hello', encoding='utf-8')
    monkeypatch.setattr(ms, 'scan_roots', lambda: [root.resolve()])
    monkeypatch.setattr(ms, '_event', lambda message: None)
    monkeypatch.setattr(ms, 'READ_BUDGET', 3)
    monkeypatch.setattr(ms, '_reads', 0)
    for _ in range(3):
        assert ms.read_file(str(root / 'a.md'))['text'] == 'hello'
    assert 'submit_draft now' in ms.list_dir(str(root))['error']
    def fake(method, path, **kwargs):
        return httpx.Response(200, json={'date': '2026-10-26'}, request=httpx.Request(method, 'http://x' + path))
    monkeypatch.setattr(ms, '_request', fake)
    ms.get_day_context('2026-10-26')
    assert 'submit_draft now' in ms.read_file(str(root / 'a.md'))['error']
