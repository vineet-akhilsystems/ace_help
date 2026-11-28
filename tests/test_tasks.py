from unittest.mock import AsyncMock
import pytest
from fastapi.testclient import TestClient
from backend import app_tasks
from backend.app_tasks import TaskDraft, check_drafts, snap
from backend.main import app

HEADERS = {'X-ACE-Client': '1'}
FORM = {'options': {'task_type': [{'text': 'Bug'}], 'priority': [{'text': 'High'}, {'text': 'Medium'}],
                    'client_name': [{'text': 'Aster RV Hospital'}, {'text': 'Aster MIMS Calicut'}],
                    'module': [{'text': 'EMR'}, {'text': 'Oracle - HIS\xa0 Interface'}],
                    'frd_nature': [{'text': 'Low'}], 'task_status': [{'text': 'Open'}, {'text': 'Working'}]}}


def draft(**change):
    data = dict(taskType='Bug', priority='High', client='Aster RV Hospital', module='EMR', status='Open',
                targetDate='2026-10-01T18:00', effortDays=1, keyword='vitals', description='Vitals not saving',
                clientRemarks='Reported by ward', employeeRemarks='Analysis in progress.')
    return TaskDraft(**{**data, **change})


def test_snap_returns_exact_ace_text():
    choices = [o['text'] for o in FORM['options']['module']]
    assert snap('oracle - his interface', choices) == 'Oracle - HIS\xa0 Interface'
    assert snap('Aster Calicut', ['Aster RV Hospital', 'Aster MIMS Calicut']) == 'Aster MIMS Calicut'
    assert snap('Aster', ['Aster RV Hospital', 'Aster MIMS Calicut']) == ''
    assert snap('', choices) == ''


def test_drafts_must_use_ace_options():
    check_drafts([draft()], FORM)
    with pytest.raises(ValueError):
        check_drafts([draft(client='Aster RV')], FORM)
    with pytest.raises(ValueError):
        check_drafts([draft(frdNature='Urgent')], FORM)


def test_padded_ace_options_survive_whitespace_stripping():
    form = {'options': {**FORM['options'], 'client_name': [{'text': 'Cloud LIS '}],
                        'module': [{'text': 'Oracle - HIS  Interface'}]}}
    # TaskDraft strips "Cloud LIS " to "Cloud LIS"; the fill must still use ACE's exact text.
    d = draft(client='Cloud LIS ', module='oracle - his interface')
    check_drafts([d], form)
    assert d.client == 'Cloud LIS ' and d.module == 'Oracle - HIS  Interface'
    with pytest.raises(ValueError):
        check_drafts([draft(client='Cloud')], form)


def test_fill_validates_before_browser_and_has_no_save(monkeypatch):
    from backend.main import creator
    import backend.main as main
    fill = AsyncMock(return_value={'tasks': [], 'notStarted': [], 'saved': False})
    monkeypatch.setattr(creator, 'fill', fill)
    monkeypatch.setattr(main, 'load_form', lambda: FORM)
    good = draft().model_dump(mode='json')
    with TestClient(app) as client:
        assert client.post('/tasks/fill', json=[{**good, 'client': 'Unknown'}], headers=HEADERS).status_code == 422
        assert client.post('/tasks/fill', json=[{**good, 'effortDays': 0}], headers=HEADERS).status_code == 422
        assert client.post('/tasks/fill', json=[], headers=HEADERS).status_code == 422
        fill.assert_not_awaited()
        assert client.post('/tasks/fill', json=[good], headers=HEADERS).json()['saved'] is False
    assert not any('save' in path.lower() for path in app.openapi()['paths'])


def test_planned_drafts_snap_and_default(monkeypatch):
    import asyncio
    from datetime import date
    from backend.services import providers
    monkeypatch.setattr(app_tasks, 'load_form', lambda: FORM)
    notes = 'Aster Calicut EMR vitals not saving, high priority'
    async def fake(agent, prompt, schema):
        assert agent == 'antigravity'
        return {'tasks': [{'source': 'Aster Calicut EMR vitals not saving', 'client': 'Aster Calicut', 'module': 'EMRs',
                           'priority': 'high', 'keyword': 'vitals', 'description': 'd'}]}
    monkeypatch.setattr(providers, 'agent_json', fake)
    [task] = asyncio.run(app_tasks.make_task_drafts(notes, app_tasks.TaskDefaults(taskType='Bug'), date(2026, 10, 2)))
    assert (task['client'], task['module'], task['priority'], task['status']) == ('Aster MIMS Calicut', 'EMR', 'High', 'Open')
    assert task['targetDate'] == '2026-10-03T18:00'  # Friday -> Saturday (working day)
    assert task['effortDays'] == 1 and len(task['warnings']) == 2
    assert task['clientRemarks'] == 'No remarks from the client; we found this issue and raised it from our side.'
    assert task['employeeRemarks'] == ('I worked on this for EMR; the details are in the description. '
                                       'Status: in progress from my side.')


def test_agent_employee_remarks_are_kept_without_file_names(monkeypatch):
    import asyncio
    from datetime import date
    from backend.services import providers
    monkeypatch.setattr(app_tasks, 'load_form', lambda: FORM)
    notes = 'EMR vitals not saving'
    async def fake(agent, prompt, schema):
        assert 'employeeRemarks' in prompt and 'employeeRemarks' in schema['$defs']['Suggestion']['properties']
        return {'tasks': [{'source': notes, 'client': 'Aster Calicut', 'module': 'EMRs', 'keyword': 'vitals',
                           'description': 'Successfully took ownership of the vitals save fix.',
                           'employeeRemarks': 'We successfully traced it to the save call in vitals_form.py; '
                                              'the fix is pending testing from our side.'}]}
    monkeypatch.setattr(providers, 'agent_json', fake)
    [task] = asyncio.run(app_tasks.make_task_drafts(notes, app_tasks.TaskDefaults(taskType='New Requirement'),
                                                    date(2026, 10, 2)))
    assert task['description'] == 'Worked on the vitals save fix.'  # boastful words dropped
    assert task['employeeRemarks'] == ('We traced it to the save call; the fix is pending testing from our side. '
                                       'Status: in progress from my side.')
    # This form has no "New Requirement" option, so the type stays empty and the remark stays general.
    assert task['clientRemarks'] == 'No remarks from the client; this work was raised from our side.'


def test_completed_status_ends_the_employee_remark():
    remark = app_tasks.employee_remark('I built the triage alert view for doctors.', 'Augastam ai', None, 'Completed')
    assert remark == 'I built the triage alert view for doctors. Status: completed and delivered from my side.'


ACE_FORM = {'options': {'task_type': [{'text': 'Bug'}, {'text': 'New Requirement'}],
                        'priority': [{'text': 'Medium'}, {'text': 'High'}],
                        'client_name': [{'text': 'Augastam (New Product) '}], 'module': [{'text': 'Augastam ai'}],
                        'frd_nature': [{'text': 'Medium'}], 'task_status': [{'text': 'Open'}]}}


def test_timesheet_rows_become_linked_ticket_drafts():
    from datetime import date
    days = [app_tasks.TimesheetDay(date=date(2026, 10, 27), tasks=[app_tasks.TimesheetRow(
        index=2, description='I fixed the vitals template rendering for doctors on the summary screen.', minutes=150)])]
    [task] = app_tasks.ticket_drafts_for_timesheet(days, ACE_FORM, date(2026, 10, 28))
    assert (task['taskType'], task['priority'], task['client'], task['module'], task['frdNature'], task['status']) == (
        'New Requirement', 'Medium', 'Augastam (New Product) ', 'Augastam ai', 'Medium', 'Open')
    assert task['link'] == {'date': '2026-10-27', 'index': 2}
    assert task['description'].startswith('I fixed the vitals') and task['keyword'] == 'vitals, template'
    assert task['effortDays'] == 0.25
    assert task['clientRemarks'] == 'No remarks from the client; this is a new requirement raised from our side.'
    assert task['employeeRemarks'] == ('I worked on this for Augastam ai on Tue, 27 Oct 2026; the details '
                                       'are in the description. Status: in progress from my side.')
    assert task['targetDate'] == '2026-10-29T18:00' and task['workDate'] == '2026-10-27' and task['warnings'] == []
    TaskDraft(**{k: v for k, v in task.items() if k not in ('link', 'workDate')})


def test_new_tickets_match_by_description_only_once():
    from backend.app_models import Ticket
    text = 'I reviewed the discharge summary API data with the backend team and corrected the wrong values.'
    assigned = [Ticket(ticket='ASPL-100001', description=text), Ticket(ticket='ASPL-100002', description=text[:45]),
                Ticket(ticket='ASPL-100003', description='Something else entirely')]
    assert app_tasks.match_new_tickets([text, 'Nothing saved for this'], assigned, ['ASPL-100002']) == ['ASPL-100001', None]
    # Two unknown candidates for one description is ambiguous, so nothing is linked.
    assert app_tasks.match_new_tickets([text], assigned, []) == [None]


def test_link_tickets_endpoint_reads_ace(monkeypatch):
    from backend import main
    from backend.app_models import Ticket
    monkeypatch.setattr(main.portal, 'tickets', AsyncMock(return_value=[Ticket(ticket='ASPL-100009', description='New work item')]))
    with TestClient(app) as client:
        res = client.post('/tasks/link-tickets', json={'descriptions': ['New work item'], 'known': []}, headers=HEADERS)
    assert res.status_code == 200 and res.json()['links'] == ['ASPL-100009']


def test_strict_schema_requires_every_field_and_keeps_field_names():
    from backend.services.providers import strict_schema
    schema = strict_schema({'title': 'X', 'type': 'object', 'properties': {
        'title': {'type': 'string', 'title': 'Title'}, 'note': {'anyOf': [{'type': 'string'}, {'type': 'null'}], 'default': None}}})
    assert schema == {'type': 'object', 'properties': {'title': {'type': 'string'},
                      'note': {'anyOf': [{'type': 'string'}, {'type': 'null'}]}},
                      'required': ['title', 'note'], 'additionalProperties': False}


def test_existing_ticket_is_kept_only_when_it_is_mine(monkeypatch):
    import asyncio
    from datetime import date
    from backend.app_models import Ticket
    from backend.services import providers
    monkeypatch.setattr(app_tasks, 'load_form', lambda: FORM)
    prompts = []
    async def fake(agent, prompt, schema):
        prompts.append(prompt)
        base = {'keyword': 'k', 'description': 'd'}
        return {'tasks': [{**base, 'source': 'vitals fix', 'existingTicket': 'ASPL-170001'},
                          {**base, 'source': 'new report', 'existingTicket': 'ASPL-999999'}]}
    monkeypatch.setattr(providers, 'agent_json', fake)
    mine = [Ticket(ticket='ASPL-170001', description='Vitals not saving', status='Open')]
    tasks = asyncio.run(app_tasks.make_task_drafts('vitals fix and new report', app_tasks.TaskDefaults(taskType='Bug'),
                                                    date(2026, 10, 28), existing=mine))
    assert [t['existingTicket'] for t in tasks] == ['ASPL-170001', None]
    assert 'ASPL-170001 (Open): Vitals not saving' in prompts[0]


def test_saved_ticket_is_never_saved_twice(monkeypatch, tmp_path):
    import asyncio
    monkeypatch.setattr(app_tasks, 'RUNTIME', tmp_path)  # never the real runtime/tasks_saved.json
    creator = app_tasks.TaskCreator(session=None)
    d = draft()
    fp = __import__('hashlib').sha256(d.model_dump_json(exclude={'warnings', 'source'}).encode()).hexdigest()
    creator.saved[fp] = {'status': 'saved', 'ticket': 'ASPL-170002'}
    result = asyncio.run(creator.fill_one(1, d, save=True))
    assert result['ticket'] == 'ASPL-170002' and 'not saved again' in result['message']


def test_saved_guard_survives_a_backend_restart(monkeypatch, tmp_path):
    import asyncio
    monkeypatch.setattr(app_tasks, 'RUNTIME', tmp_path)
    d = draft()
    fp = __import__('hashlib').sha256(d.model_dump_json(exclude={'warnings', 'source'}).encode()).hexdigest()
    app_tasks.TaskCreator(session=None).remember_saved(fp, {'status': 'saved', 'ticket': 'ASPL-170002'})
    second = app_tasks.TaskCreator(session=None)  # the restarted backend
    result = asyncio.run(second.fill_one(1, d, save=True))
    assert result['ticket'] == 'ASPL-170002' and result['message'] == 'Already saved in ACE; not saved again.'
    (tmp_path / 'tasks_saved.json').write_text('{broken', encoding='utf-8')
    assert app_tasks.TaskCreator(session=None).saved == {}


def test_create_finds_ticket_number_when_ace_does_not_show_it(monkeypatch, tmp_path):
    from backend import main
    from backend.app_models import Ticket
    monkeypatch.setattr(main.creator, 'saved_file', tmp_path / 'tasks_saved.json')  # the found number is recorded
    monkeypatch.setattr(main.creator, 'saved', {})
    monkeypatch.setattr(app_tasks, 'load_form', lambda: FORM)
    monkeypatch.setattr(main, 'load_form', lambda: FORM)
    monkeypatch.setattr(main.creator, 'fill', AsyncMock(return_value={'tasks': [
        {'index': 1, 'keyword': 'vitals', 'status': 'unconfirmed', 'ticket': None, 'message': 'x'}], 'notStarted': [], 'saved': False}))
    monkeypatch.setattr(main.portal, 'tickets', AsyncMock(return_value=[Ticket(ticket='ASPL-170003', description='Vitals not saving')]))
    monkeypatch.setattr(main.portal, 'ticket_cache', [])
    with TestClient(app) as client:
        res = client.post('/tasks/create', json=[draft().model_dump(mode='json')], headers=HEADERS).json()
    assert res['tasks'][0]['ticket'] == 'ASPL-170003' and res['tasks'][0]['status'] == 'saved'


def test_keywords_fit_ace_25_characters():
    assert app_tasks.short_keyword('Augastam Workspace Claude Setup') == 'Augastam Workspace Claude'
    assert app_tasks.short_keyword('vitals, template, rendering') == 'vitals, template'
    assert app_tasks.short_keyword('Supercalifragilisticexpialidocious') == 'Supercalifragilisticexpia'
    assert app_tasks.short_keyword(' short  one ') == 'short one'
    with pytest.raises(ValueError):
        draft(keyword='x' * 26)


def test_one_failed_ticket_does_not_stop_the_rest(monkeypatch, tmp_path):
    import asyncio
    monkeypatch.setattr(app_tasks, 'RUNTIME', tmp_path)
    creator = app_tasks.TaskCreator(session=type('S', (), {'lock': asyncio.Lock()})())
    calls = []
    async def one(index, d, save=False, known=(), match_assignee=False):
        calls.append(index)
        return {'index': index, 'status': 'interrupted' if index == 1 else 'saved', 'ticket': None}
    monkeypatch.setattr(creator, 'fill_one', one)
    result = asyncio.run(creator.fill([draft(), draft(keyword='b'), draft(keyword='c')], save=True))
    assert calls == [1, 2, 3] and result['notStarted'] == [] and result['saved'] is True


def test_save_refuses_a_form_holding_an_existing_ticket(monkeypatch, tmp_path):
    import asyncio
    from backend.app_session import PortalError
    monkeypatch.setattr(app_tasks, 'RUNTIME', tmp_path)
    clicked = []
    class Locator:
        async def click(self): clicked.append(True)
    class Page:
        async def evaluate(self, script, arg=None): return {'id': '18342', 'label': 'Update'}
        def locator(self, selector): return Locator()
        def on(self, *a): pass
        def remove_listener(self, *a): pass
    with pytest.raises(PortalError):
        asyncio.run(app_tasks.TaskCreator(session=None).save_page(Page()))
    assert clicked == []


def test_past_work_records_its_day_but_targets_the_future(monkeypatch):
    import asyncio
    from datetime import date
    from backend.services import providers
    monkeypatch.setattr(app_tasks, 'load_form', lambda: FORM)
    async def fake(agent, prompt, schema):
        base = {'keyword': 'k', 'description': 'd'}
        return {'tasks': [{**base, 'source': 'vitals fix', 'workDate': '2026-10-21'},
                          {**base, 'source': 'new report', 'workDate': '2026-11-30'},   # future: ignored
                          {**base, 'source': 'old bug', 'workDate': None}]}
    monkeypatch.setattr(providers, 'agent_json', fake)
    tasks = asyncio.run(app_tasks.make_task_drafts('vitals fix, new report, old bug', app_tasks.TaskDefaults(taskType='Bug'),
                                                    date(2026, 10, 28)))
    assert [(t['workDate'], t['targetDate']) for t in tasks] == [
        ('2026-10-21', '2026-10-29T18:00'), (None, '2026-10-29T18:00'), (None, '2026-10-29T18:00')]  # ACE rejects past targets


# ---------- no second ticket with the same description ----------

def stub_creator(monkeypatch, tmp_path, first=175001, fail_after_click=False):
    """A TaskCreator whose ACE page work is faked; each Save returns the next number (no number when first is None,
    like ACE usually does; an error after the click when fail_after_click)."""
    import asyncio
    monkeypatch.setattr(app_tasks, 'RUNTIME', tmp_path)

    class Session:
        lock = asyncio.Lock()
        async def is_login(self, page): return False

    class Page:
        def is_closed(self): return False
        async def screenshot(self, path, full_page): pass
        async def bring_to_front(self): pass
        async def close(self): pass

    creator, saves = app_tasks.TaskCreator(Session()), []

    async def open_form(): return Page()
    async def fill_page(page, d): pass
    async def read_values(page): return {}
    async def save_page(page, before_click=None):
        before_click()
        saves.append(page)
        if fail_after_click:
            from backend.app_session import PortalError
            raise PortalError('ACE stopped answering.')
        return (f'ASPL-{first + len(saves) - 1}' if first else None), 'Saved'
    monkeypatch.setattr(creator, 'open_form', open_form)
    monkeypatch.setattr(creator, 'fill_page', fill_page)
    monkeypatch.setattr(creator, 'read_values', read_values)
    monkeypatch.setattr(creator, 'save_page', save_page)
    monkeypatch.setattr(creator, 'differences', lambda actual, d: [])
    return creator, saves


def create(creator, drafts, **kw):
    import asyncio
    return asyncio.run(creator.fill(drafts, save=True, **kw))['tasks']


def test_same_description_is_not_saved_twice(monkeypatch, tmp_path):
    creator, saves = stub_creator(monkeypatch, tmp_path)
    [first] = create(creator, [draft()])
    assert (first['status'], first['ticket']) == ('saved', 'ASPL-175001')
    [second] = create(creator, [draft(targetDate='2026-10-02T18:00', priority='Medium')])
    assert (second['status'], second['ticket']) == ('duplicate', 'ASPL-175001')
    assert second['message'] == 'Not created: a ticket with the same description already exists as ASPL-175001.'
    assert len(saves) == 1


def test_description_matches_ignore_case_spacing_punctuation(monkeypatch, tmp_path):
    creator, saves = stub_creator(monkeypatch, tmp_path)
    create(creator, [draft(description='Fixed the OCR upload.')])
    [again] = create(creator, [draft(description='fixed  the ocr upload', keyword='ocr')])
    assert (again['status'], again['ticket']) == ('duplicate', 'ASPL-175001') and len(saves) == 1


def test_known_ace_ticket_blocks_save(monkeypatch, tmp_path):
    from backend.app_models import Ticket
    creator, saves = stub_creator(monkeypatch, tmp_path)
    [same] = create(creator, [draft()], known=[Ticket(ticket='ASPL-175450', description='Vitals not saving')])
    assert (same['status'], same['ticket']) == ('duplicate', 'ASPL-175450')
    start = 'Vitals not saving on the nurse workbench after'  # 40+ characters, shortened by ACE with "…"
    [cut] = create(creator, [draft(description=start + ' the template update')],
                   known=[Ticket(ticket='ASPL-175451', description=start + '…')])
    assert (cut['status'], cut['ticket']) == ('duplicate', 'ASPL-175451')
    [short] = create(creator, [draft(description='Vitals not saving on the ward')],
                     known=[Ticket(ticket='ASPL-175452', description='Vitals not saving')])
    assert short['status'] == 'saved' and len(saves) == 1


def test_two_same_drafts_in_one_batch_create_one_ticket(monkeypatch, tmp_path):
    creator, saves = stub_creator(monkeypatch, tmp_path)
    results = create(creator, [draft(), draft(keyword='vitals again', targetDate='2026-10-02T18:00')])
    assert [(r['status'], r['ticket']) for r in results] == [('saved', 'ASPL-175001'), ('duplicate', 'ASPL-175001')]
    assert len(saves) == 1


def test_saved_record_is_shared_between_creators(monkeypatch, tmp_path):
    import json
    mine, my_saves = stub_creator(monkeypatch, tmp_path)
    agent, agent_saves = stub_creator(monkeypatch, tmp_path, first=190001)  # both exist before either saves
    create(mine, [draft()])
    [refused] = create(agent, [draft(priority='Medium')])
    assert (refused['status'], refused['ticket']) == ('duplicate', 'ASPL-175001') and agent_saves == []
    create(agent, [draft(description='Other work', keyword='other')])
    record = json.loads((tmp_path / 'tasks_saved.json').read_text(encoding='utf-8'))
    assert sorted(r['ticket'] for r in record.values()) == ['ASPL-175001', 'ASPL-190001']
    [back] = create(mine, [draft(description='other work.', keyword='other2')])
    assert (back['status'], back['ticket']) == ('duplicate', 'ASPL-190001') and len(my_saves) == 1


def test_duplicate_of_a_save_without_a_number_says_so(monkeypatch, tmp_path):
    creator, saves = stub_creator(monkeypatch, tmp_path)
    creator.remember_saved('earlier', {'status': 'unconfirmed', 'ticket': None,
                                       'descriptionKey': app_tasks.description_key('Vitals not saving')})
    [result] = create(creator, [draft()])
    assert (result['status'], result['ticket']) == ('duplicate', None) and saves == []
    assert result['message'] == ('Not created: a ticket with the same description already exists '
                                 '(saved earlier by this app; number not known).')


def test_error_after_the_save_click_is_unconfirmed_and_blocks_a_retry(monkeypatch, tmp_path):
    creator, saves = stub_creator(monkeypatch, tmp_path, fail_after_click=True)
    [first] = create(creator, [draft()])
    assert (first['status'], first['ticket']) == ('unconfirmed', None)
    assert first['message'] == 'Save was clicked but ACE did not confirm it. Check ACE before trying again.'
    [retry] = create(creator, [draft(priority='Medium')])
    assert retry['status'] == 'duplicate' and len(saves) == 1


def test_a_full_listed_description_is_not_a_prefix_of_a_longer_one(monkeypatch, tmp_path):
    from backend.app_models import Ticket
    creator, saves = stub_creator(monkeypatch, tmp_path)
    listed = 'Login fails on the registration desk with wrong password'
    [longer] = create(creator, [draft(description=listed + ' on the mobile app')],
                      known=[Ticket(ticket='ASPL-175460', description=listed)])
    assert longer['status'] == 'saved'
    [cut] = create(creator, [draft(description=listed + ' on the web app', keyword='web')],
                   known=[Ticket(ticket='ASPL-175461', description=listed + '...')])
    assert (cut['status'], cut['ticket']) == ('duplicate', 'ASPL-175461')
    [mid_word] = create(creator, [draft(description=listed + 'word reset', keyword='reset')],
                        known=[Ticket(ticket='ASPL-175462', description=listed + '…')])
    assert mid_word['status'] == 'saved' and len(saves) == 2


def test_found_number_is_kept_for_later_duplicates(monkeypatch, tmp_path):
    from backend import main
    from backend.app_models import Ticket
    creator, saves = stub_creator(monkeypatch, tmp_path, first=None)  # ACE shows no number
    monkeypatch.setattr(main, 'creator', creator)
    monkeypatch.setattr(main, 'load_form', lambda: FORM)
    monkeypatch.setattr(main.portal, 'tickets', AsyncMock(return_value=[Ticket(ticket='ASPL-170003', description='Vitals not saving')]))
    monkeypatch.setattr(main.portal, 'ticket_cache', [])
    with TestClient(app) as client:
        first = client.post('/tasks/create', json=[draft().model_dump(mode='json')], headers=HEADERS).json()['tasks'][0]
        again = client.post('/tasks/create', json=[draft(priority='Medium').model_dump(mode='json')], headers=HEADERS).json()['tasks'][0]
    assert (first['status'], first['ticket']) == ('saved', 'ASPL-170003')
    assert (again['status'], again['ticket']) == ('duplicate', 'ASPL-170003') and len(saves) == 1


def test_a_stale_copy_never_drops_a_ticket_number(monkeypatch, tmp_path):
    creator, _ = stub_creator(monkeypatch, tmp_path)
    other, _ = stub_creator(monkeypatch, tmp_path)
    creator.remember_saved('fp', {'status': 'unconfirmed', 'ticket': None, 'descriptionKey': 'x'})
    other.reload_saved()  # other now holds the entry without a number
    creator.record_number('x', 'ASPL-175470')
    other.remember_saved('fp2', {'status': 'saved', 'ticket': 'ASPL-175471', 'descriptionKey': 'y'})
    assert {k: v['ticket'] for k, v in app_tasks.TaskCreator(None).saved.items()} == {'fp': 'ASPL-175470', 'fp2': 'ASPL-175471'}


def test_own_work_duplicate_is_by_description_only(monkeypatch, tmp_path):
    creator, saves = stub_creator(monkeypatch, tmp_path)
    create(creator, [draft(assignTo='Vineet Kukreti')])
    [other] = create(creator, [draft(assignTo='Gaurav Bagouli')])
    assert other['status'] == 'duplicate' and len(saves) == 1


def test_assignment_duplicate_needs_the_same_person(monkeypatch, tmp_path):
    creator, saves = stub_creator(monkeypatch, tmp_path)
    create(creator, [draft(assignTo='Gaurav Bagouli')], match_assignee=True)
    [naveen] = create(creator, [draft(assignTo='Naveen Shekhar Mishra')], match_assignee=True)
    [gaurav] = create(creator, [draft(assignTo='Gaurav  Bagouli', priority='Medium')], match_assignee=True)
    assert (naveen['status'], gaurav['status'], gaurav['ticket']) == ('saved', 'duplicate', 'ASPL-175001')
    assert len(saves) == 2


def test_an_unreadable_saved_record_is_kept_aside(monkeypatch, tmp_path):
    import json
    (tmp_path / 'tasks_saved.json').write_text('{broken', encoding='utf-8')
    creator, _ = stub_creator(monkeypatch, tmp_path)
    [backup] = tmp_path.glob('tasks_saved.json.bak-*')
    assert backup.read_text(encoding='utf-8') == '{broken'
    create(creator, [draft()])
    assert list(json.loads((tmp_path / 'tasks_saved.json').read_text(encoding='utf-8')).values())[0]['ticket'] == 'ASPL-175001'
    assert not list(tmp_path.glob('*.tmp'))


def test_a_found_number_goes_only_to_that_persons_entries(monkeypatch, tmp_path):
    creator, _ = stub_creator(monkeypatch, tmp_path)
    key = app_tasks.description_key('Vitals not saving')
    for fp, person in (('mine', 'Vineet Kukreti'), ('other', 'Gaurav Bagouli'), ('old', '')):
        creator.remember_saved(fp, {'status': 'unconfirmed', 'ticket': None, 'descriptionKey': key, 'assignee': person})
    creator.record_number('Vitals not saving', 'ASPL-175490', 'vineet  kukreti')
    saved = app_tasks.TaskCreator(None).saved
    assert {fp: (r['status'], r['ticket']) for fp, r in saved.items()} == {
        'mine': ('saved', 'ASPL-175490'), 'other': ('unconfirmed', None), 'old': ('saved', 'ASPL-175490')}


def test_timesheet_ticket_drafts_use_the_persons_client_and_module(monkeypatch):
    from datetime import date
    monkeypatch.setenv('ACE_TS_CLIENT', 'Akhil HR')
    monkeypatch.setenv('ACE_TS_MODULE', 'Recruitment')
    form = {'options': {**ACE_FORM['options'], 'client_name': [{'text': 'Akhil HR'}],
                        'module': [{'text': 'Recruitment'}]}}
    days = [app_tasks.TimesheetDay(date=date(2026, 10, 27), tasks=[app_tasks.TimesheetRow(
        index=0, description='I interviewed two candidates for the nurse openings and shared my notes.', minutes=120)])]
    [task] = app_tasks.ticket_drafts_for_timesheet(days, form, date(2026, 10, 28))
    assert (task['client'], task['module'], task['warnings']) == ('Akhil HR', 'Recruitment', [])


def test_task_options_give_own_work_defaults(monkeypatch):
    import backend.main as main
    monkeypatch.setattr(main, 'load_form', lambda: FORM)
    monkeypatch.setenv('ACE_TS_CLIENT', 'Aster RV Hospital')
    monkeypatch.setenv('ACE_TS_MODULE', 'EMR')
    with TestClient(app) as client:
        body = client.get('/task-options', headers=HEADERS).json()
    assert body['ownWork'] == {'client': 'Aster RV Hospital', 'module': 'EMR'}
