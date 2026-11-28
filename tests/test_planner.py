from datetime import date
from backend.services import planner
from backend.app_rules import minutes


def test_humanize_strips_files_paths_and_hashes():
    text = ('I fixed the vitals table in PatientSummary.jsx and backend/services/planner.py (commit 3f9a2c1b) '
            r'and shared C:\Users\HP\docs\handover.docx with Nitin.')
    clean = planner.humanize(text)
    for bad in ('.jsx', '.py', '3f9a2c1b', 'C:', 'handover'):
        assert bad not in clean
    assert clean.startswith('I fixed the vitals table') and clean.endswith('with Nitin.')
    assert planner.humanize('Tested API v2.0 on 12 Sep with Rahul.') == 'Tested API v2.0 on 12 Sep with Rahul.'


def test_ticket_description_has_no_worked_on_prefix():
    items = [planner.PlannedItem(description='I fixed the null fields issue in the clinical record API for ASPL-169999.',
                                 ticket='ASPL-169999')]
    result = planner.build_day_plan(date(2026, 9, 24), items, [])
    assert result.tasks[0].description == '[ASPL-169999] I fixed the null fields issue in the clinical record API.'


def test_build_day_plan_prefixes_ticket_and_keeps_evidence():
    items = [planner.PlannedItem(description='I fixed the vitals template rendering for doctors.', ticket='ASPL-172905',
                                 reason='Agent match', evidence='Daily note item 1', durationMinutes=None)]
    result = planner.build_day_plan(date(2026,10,26), items, [])
    task = result.tasks[0]
    assert task.description.startswith('[ASPL-172905] I fixed')
    assert task.evidence == 'Daily note item 1'
    assert result.workplace == 'Office'
    assert 540 <= sum(minutes(t.end) - minutes(t.start) for t in result.tasks) < 570


def test_build_day_plan_humanizes():
    items = [planner.PlannedItem(description='I updated planner.py (commit 3f9a2c1b) for the summary screen.',
                                 ticket=None, reason=None, evidence='x', durationMinutes=None)]
    desc = planner.build_day_plan(date(2026,10,26), items, []).tasks[0].description
    assert '.py' not in desc and '3f9a2c1b' not in desc


def test_humanize_keeps_punctuation_and_adds_no_control_characters():
    assert planner.humanize('I updated the api , then tested.') == 'I updated the api, then tested.'
    assert planner.humanize('I fixed the screen in app.py , and tested it with .') == 'I fixed the screen, and tested it.'
    assert planner.humanize('I worked with the team in Delhi.') == 'I worked with the team in Delhi.'
    assert not any(ord(ch) < 32 for ch in planner.humanize('I ran it in run.py , then with . and to .'))


def test_backend_source_has_no_hidden_control_characters():
    # A regex like r'\b' typed through a shell can turn into a raw backspace byte and silently stop matching.
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    files = [p for folder in ('backend', 'tests') for p in (root / folder).rglob('*.py')]
    files += [*(root / 'agent').rglob('*.md'), *(root / '.claude' / 'skills').rglob('*.md'), root / 'CLAUDE.md']
    bad = [str(p.relative_to(root)) for p in files if any(b < 32 and b not in (9, 10, 13) for b in p.read_bytes())]
    assert bad == []


def test_soften_keeps_entries_plain_and_modest():
    assert planner.soften('Successfully fixed the login page and seamlessly tested it.') == \
        'Fixed the login page and tested it.'
    assert planner.soften('I took full ownership of the report and spearheaded the review, leveraging the old API.') \
        == 'I worked on the report and led the review, using the old API.'
    plain = 'I fixed the vitals chart on the summary screen; testing is still in progress.'
    assert planner.soften(plain) == plain and planner.humanize(plain) == plain


def test_notes_become_rows_without_an_ai_helper():
    from types import SimpleNamespace
    from backend.services.planner import notes_to_items
    notes = """- interviewed two candidates for the nurse role 2h
    * Weekly HR meeting with the team (45 min)
    1. updated the leave policy document for ASPL-172905

    prepared payslips for November"""
    tickets = [SimpleNamespace(ticket='ASPL-172905')]
    items, warnings = notes_to_items(notes, tickets)
    assert [i.description for i in items] == [
        'Interviewed two candidates for the nurse role.', 'Weekly HR meeting with the team.',
        'Updated the leave policy document.', 'Prepared payslips for November.']
    assert [i.durationMinutes for i in items] == [120, 45, None, None]
    assert [i.taskName for i in items] == ['Conduct Interview', 'Meeting', 'Documentation', None]
    assert items[2].ticket == 'ASPL-172905' and warnings == []


def test_one_line_of_notes_splits_on_semicolons_and_caps_rows():
    from backend.services.planner import notes_to_items
    items, _ = notes_to_items('checked the report; sent it to finance')
    assert [i.description for i in items] == ['Checked the report.', 'Sent it to finance.']
    items, warnings = notes_to_items('\n'.join(f'task {n}' for n in range(15)))
    assert len(items) == 12 and 'first 12' in warnings[0]
