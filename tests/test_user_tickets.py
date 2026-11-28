from datetime import date
from backend.app_models import Ticket
from backend.services import user_tickets as ut

ROWS = [
    {'ASPL#': 'ASPL-172905', 'Description': 'Claude skills', 'Module Name': 'Augastam ai', 'Task Name': 'Bug',
     'ASPL Status': 'Completed', 'Employee Name': 'Vineet  Kukreti', 'Assigned On': '26/10/2026 13:06',
     'Date': '26/10/2026', 'CompletedBy': 'Vineet  Kukreti', 'CompletedOn': '26/10/2026 13:06'},
    {'ASPL#': 'ASPL-170001', 'Description': 'Someone else', 'Module Name': 'Augastam ai', 'Task Name': 'Bug',
     'ASPL Status': 'Open', 'Employee Name': 'Amit Kumar', 'Assigned On': '20/10/2026 10:00',
     'Date': '20/10/2026', 'CompletedBy': None, 'CompletedOn': None},
    {'ASPL#': 'ASPL-170002', 'Description': 'Finished for Amit', 'Module Name': 'Augastam ai', 'Task Name': 'Activity',
     'ASPL Status': 'Completed', 'Employee Name': 'Amit Kumar', 'Assigned On': None,
     'Date': '01/10/2026', 'CompletedBy': 'vineet kukreti', 'CompletedOn': '02/10/2026 18:00'},
]


def test_rows_filter_by_assignee_with_double_space():
    tickets = ut.rows_to_user_tickets(ROWS, 'Vineet Kukreti')
    assert [t.ticket for t in tickets] == ['ASPL-172905', 'ASPL-170002']
    assert tickets[0].assignedOn == date(2026, 10, 26) and tickets[0].completedByMe
    assert tickets[1].completedByMe and tickets[1].assignedOn == date(2026, 10, 1)


def test_load_falls_back_when_db_import_fails(monkeypatch, tmp_path):
    monkeypatch.setenv('ACE_MCP_PATH', str(tmp_path / 'missing'))
    fallback = [Ticket(ticket='ASPL-169999', description='First task', module='Augastam ai', taskType='Bug', status='Open')]
    tickets, warning = ut.load_user_tickets(fallback)
    assert [t.ticket for t in tickets] == ['ASPL-169999'] and not tickets[0].completedByMe
    assert warning == 'ACE ticket database unavailable; using your scraped Assigned list.'


def test_rank_puts_open_and_near_dates_first():
    tickets = ut.rows_to_user_tickets(ROWS, 'Vineet Kukreti')
    tickets.append(ut.UserTicket(ticket='ASPL-160000', description='open old', status='Working',
                                 assignedOn=date(2026, 1, 1)))
    ranked = ut.rank_for_day(tickets, date(2026, 10, 3))
    assert [t.ticket for t in ranked] == ['ASPL-160000', 'ASPL-170002', 'ASPL-172905']


def test_qa_approved_tickets_rank_after_open_ones():
    from datetime import date
    from backend.services.user_tickets import UserTicket, rank_for_day
    approved = UserTicket(ticket='ASPL-173238', description='Speech routing', status='QA Approved',
                          assignedOn=date(2026, 11, 18))
    open_one = UserTicket(ticket='ASPL-174682', description='Auto assign', status='Open', assignedOn=date(2026, 10, 1))
    assert [t.ticket for t in rank_for_day([approved, open_one], date(2026, 11, 19))] == ['ASPL-174682', 'ASPL-173238']


def test_load_reads_the_database_once_within_the_cache_time(monkeypatch, tmp_path):
    package = tmp_path / 'ace_mcp' / 'ace'
    package.mkdir(parents=True)
    (package / '__init__.py').write_text('', encoding='utf-8')
    (package / 'tools.py').write_text(
        'CALLS = []\n'
        'def search_tickets(limit):\n'
        '    CALLS.append(limit)\n'
        "    return {'rows': [{'ASPL#': 'ASPL-174682', 'Description': 'Auto assign', 'Employee Name': 'Vineet Kukreti',"
        " 'ASPL Status': 'Open'}]}\n", encoding='utf-8')
    monkeypatch.setenv('ACE_MCP_PATH', str(tmp_path / 'ace_mcp'))
    monkeypatch.setenv('ACE_ASSIGNEE', 'Vineet Kukreti')
    monkeypatch.setattr(ut, '_cache', {})
    monkeypatch.setattr(__import__('sys'), 'path', list(__import__('sys').path))  # undo the loader's path insert
    monkeypatch.delitem(__import__('sys').modules, 'ace', raising=False)
    monkeypatch.delitem(__import__('sys').modules, 'ace.tools', raising=False)

    first, warning = ut.load_user_tickets([])
    second, _ = ut.load_user_tickets([])

    from ace import tools
    assert warning is None and [t.ticket for t in first] == [t.ticket for t in second] == ['ASPL-174682']
    assert tools.CALLS == [5000]
    monkeypatch.setattr(ut, 'CACHE_SECONDS', 0)
    ut.load_user_tickets([])
    assert tools.CALLS == [5000, 5000]


def test_new_tickets_from_the_assigned_list_are_added_to_the_database_ones(monkeypatch, tmp_path):
    # The reporting database lags behind ACE: a ticket saved minutes ago is only in the scraped Assigned list.
    package = tmp_path / 'ace_mcp' / 'ace'
    package.mkdir(parents=True)
    (package / '__init__.py').write_text('', encoding='utf-8')
    (package / 'tools.py').write_text(
        'def search_tickets(limit):\n'
        "    return {'rows': [{'ASPL#': 'ASPL-174682', 'Description': 'Auto assign', 'Employee Name': 'Vineet Kukreti',"
        " 'ASPL Status': 'Open'}]}\n", encoding='utf-8')
    monkeypatch.setenv('ACE_MCP_PATH', str(tmp_path / 'ace_mcp'))
    monkeypatch.setenv('ACE_ASSIGNEE', 'Vineet Kukreti')
    monkeypatch.setattr(ut, '_cache', {})
    monkeypatch.setattr(__import__('sys'), 'path', list(__import__('sys').path))
    monkeypatch.delitem(__import__('sys').modules, 'ace', raising=False)
    monkeypatch.delitem(__import__('sys').modules, 'ace.tools', raising=False)
    scraped = [Ticket(ticket='ASPL-174682', description='Auto assign (scraped)', status='Open'),
               Ticket(ticket='ASPL-175725', description='Pathway explorer study', status='Completed')]

    tickets, warning = ut.load_user_tickets(scraped)

    assert warning is None
    assert [t.ticket for t in tickets] == ['ASPL-174682', 'ASPL-175725']
    assert tickets[0].description == 'Auto assign'  # the database row wins for a ticket it has
    again, _ = ut.load_user_tickets(scraped)  # cached database rows, still merged
    assert [t.ticket for t in again] == ['ASPL-174682', 'ASPL-175725']
