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


def test_issue_remarks_give_root_cause_and_permanent_fix(monkeypatch):
    import asyncio
    from datetime import date
    from backend.services import providers
    monkeypatch.setattr(app_tasks, 'load_form', lambda: FORM)
    notes = 'prescription printout cut the last line because the page height was fixed; now the page grows'
    async def fake(agent, prompt, schema):
        props = schema['$defs']['Suggestion']['properties']
        assert 'rootCause' in props and 'permanentFix' in props and 'Prescription Print Issue' in prompt
        return {'tasks': [{'source': notes, 'keyword': 'Prescription Print Issue',
                           'description': 'The prescription printout cut off the last line.',
                           'employeeRemarks': 'I changed the print layout and checked it with a long prescription.',
                           'rootCause': 'the page height was fixed in the print template',
                           'permanentFix': 'the page now grows with the content.'}]}
    monkeypatch.setattr(providers, 'agent_json', fake)
    [task] = asyncio.run(app_tasks.make_task_drafts(notes, app_tasks.TaskDefaults(taskType='Bug'), date(2026, 10, 2)))
    assert task['keyword'] == 'Prescription Print Issue'
    assert task['employeeRemarks'] == ('I changed the print layout and checked it with a long prescription. '
                                       'Root cause: The page height was fixed in the print template. '
                                       'Permanent fix: The page now grows with the content. '
                                       'Status: in progress from my side.')
    # An echoed label, a closing "!" or a "none" placeholder never doubles up or reaches ACE.
    assert app_tasks.employee_remark('I fixed it.', '', None, 'Open', 'Root cause: the cache was stale!', 'n/a') == (
        'I fixed it. Root cause: The cache was stale! Status: in progress from my side.')
    assert app_tasks.employee_remark('', '', None, 'Completed', None, 'the job now retries.') == (
        'I worked on this; the details are in the description. Permanent fix: The job now retries. '
        'Status: completed and delivered from my side.')
    # No cause given: nothing is made up.
    assert app_tasks.employee_remark('I fixed it.', '', None, 'Open', None, '') == (
        'I fixed it. Status: in progress from my side.')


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
    assert task['description'].startswith('I fixed the vitals') and task['keyword'] == 'Vitals Template Rendering'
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


def test_keywords_name_the_issue():
    assert app_tasks.keywords('I fixed the HL7 parser for PostgreSQL imports') == 'HL7 Parser PostgreSQL'
    assert app_tasks.issue_keyword('vitals, save error') == 'Vitals Save Error'
    assert app_tasks.issue_keyword('OPD Print Issue') == 'OPD Print Issue'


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


def test_timesheet_ticket_drafts_use_each_rows_client_and_module():
    from datetime import date
    form = {'options': {**ACE_FORM['options'], 'client_name': [{'text': 'Augastam (New Product) '},
                                                               {'text': 'Care Aurangabad'}],
                        'module': [{'text': 'Augastam ai'}, {'text': 'Laboratory'}]}}
    days = [app_tasks.TimesheetDay(date=date(2026, 10, 27), tasks=[
        app_tasks.TimesheetRow(index=0, description='I fixed the lab report layout for Care Aurangabad.', minutes=120,
                               client='care aurangabad', module='Laboratory'),
        app_tasks.TimesheetRow(index=1, description='I worked on the chatbot prompts for our own product.', minutes=60)])]
    first, second = app_tasks.ticket_drafts_for_timesheet(days, form, date(2026, 10, 28))
    assert (first['client'], first['module'], first['warnings']) == ('Care Aurangabad', 'Laboratory', [])
    assert (second['client'], second['module']) == ('Augastam (New Product) ', 'Augastam ai')


def test_task_options_give_own_work_defaults(monkeypatch):
    import backend.main as main
    monkeypatch.setattr(main, 'load_form', lambda: FORM)
    monkeypatch.setenv('ACE_TS_CLIENT', 'Aster RV Hospital')
    monkeypatch.setenv('ACE_TS_MODULE', 'EMR')
    with TestClient(app) as client:
        body = client.get('/task-options', headers=HEADERS).json()
    assert body['ownWork'] == {'client': 'Aster RV Hospital', 'module': 'EMR'}


def test_target_date_replaces_the_date_ace_put_there(monkeypatch):
    import asyncio
    from playwright.async_api import async_playwright
    T = app_tasks.T
    # ACE opens the form with the current time in the box, and the cursor is wherever the browser puts it.
    html = (f'<input id="{T}RadDateTimePicker1_dateInput" value="30/11/2026 12:49">'
            + ''.join(f'<input id="{T}{suffix}">' for suffix in app_tasks.TEXTS.values())
            + '<input type="checkbox" id="chlstEmployee_0"><label for="chlstEmployee_0">Vivek Singh</label>')

    async def nothing(*a): pass
    monkeypatch.setattr(app_tasks, 'set_widget', nothing)
    monkeypatch.setattr(app_tasks, 'settle', nothing)

    async def run():
        async with async_playwright() as driver:
            browser = await driver.chromium.launch(channel='chrome')
            page = await browser.new_page()
            await page.set_content(html)
            await app_tasks.TaskCreator(session=None).fill_page(
                page, draft(targetDate='2026-12-07T18:00', assignTo='Vivek Singh'))
            value = await page.input_value(f'#{T}RadDateTimePicker1_dateInput')
            await browser.close()
            return value
    assert asyncio.run(run()) == '07/12/2026 18:00'


def stub_tabs(monkeypatch, tmp_path, dates):
    """The real difference check on fake ACE tabs; `dates` are the Target Dates ACE keeps, one per fill."""
    import asyncio
    monkeypatch.setattr(app_tasks, 'RUNTIME', tmp_path)
    pages, dates = [], list(dates)

    class Session:
        lock = asyncio.Lock()
        async def is_login(self, page): return False

    class Page:
        def __init__(self):
            self.values, self.closed = {}, False
            self.form = {'id': '0', 'label': 'Save & Leave Open'}
        def is_closed(self): return self.closed
        async def close(self): self.closed = True
        async def screenshot(self, path, full_page): pass
        async def bring_to_front(self): pass
        async def evaluate(self, script, arg=None): return self.form

    creator = app_tasks.TaskCreator(Session())

    async def open_form():
        pages.append(Page())
        return pages[-1]

    async def fill_page(page, d):
        page.values = {**app_tasks.expected_values(d), 'assigned': [creator.assignee_for(d)], 'targetDate': dates.pop(0)}

    async def read_values(page): return page.values

    async def save_page(page, before_click=None):
        before_click()
        return 'ASPL-175001', 'Saved'
    for name, fake in (('open_form', open_form), ('fill_page', fill_page), ('read_values', read_values),
                       ('save_page', save_page)):
        monkeypatch.setattr(creator, name, fake)
    return creator, pages


GOOD, BAD = '2026-10-01T18:00', '2026-10-01T18:30'


def test_a_tab_the_app_could_not_fill_is_filled_again_on_retry(monkeypatch, tmp_path):
    creator, pages = stub_tabs(monkeypatch, tmp_path, [BAD, GOOD])
    [first] = create(creator, [draft()])
    assert first['status'] == 'interrupted' and 'targetDate' in first['message']
    [retry] = create(creator, [draft()])
    assert (retry['status'], retry['ticket']) == ('saved', 'ASPL-175001')
    assert [p.closed for p in pages] == [True, False]  # the failed tab does not pile up


def test_a_tab_that_keeps_failing_is_filled_once_per_run(monkeypatch, tmp_path):
    creator, pages = stub_tabs(monkeypatch, tmp_path, [BAD] * 3)
    for _ in range(3):
        [result] = create(creator, [draft()])
        assert result['status'] == 'interrupted'
    assert [p.closed for p in pages] == [True, True, False]


def test_a_failed_tab_the_user_corrected_is_saved_as_it_is(monkeypatch, tmp_path):
    creator, pages = stub_tabs(monkeypatch, tmp_path, [BAD])
    create(creator, [draft()])
    pages[0].values['targetDate'] = GOOD
    [retry] = create(creator, [draft()])
    assert retry['status'] == 'saved' and len(pages) == 1


@pytest.mark.parametrize('by_hand', ['saved', 'ticket loaded', 'left the page'])
def test_a_failed_tab_finished_by_hand_is_not_filled_again(monkeypatch, tmp_path, by_hand):
    creator, pages = stub_tabs(monkeypatch, tmp_path, [BAD, GOOD])
    create(creator, [draft()])
    if by_hand == 'saved':  # ACE clears the form after "Save & Leave Open"
        pages[0].values = {}
    elif by_hand == 'ticket loaded':
        pages[0].form = {'id': '18342', 'label': 'Update'}
    else:
        pages[0].form = {'id': None, 'label': None}
    for _ in range(2):
        [retry] = create(creator, [draft()])
        assert retry['status'] == 'interrupted'
    assert len(pages) == 1 and not pages[0].closed  # filling it again could create a second ticket


def test_a_filled_tab_the_user_changed_is_not_overwritten(monkeypatch, tmp_path):
    import asyncio
    creator, pages = stub_tabs(monkeypatch, tmp_path, [GOOD, GOOD])
    asyncio.run(creator.fill([draft()]))
    pages[0].values['priority'] = 'Medium'
    for _ in range(2):
        [result] = create(creator, [draft()])
        assert result['status'] == 'interrupted' and 'priority' in result['message']
    assert len(pages) == 1 and not pages[0].closed


# ACE's Sent list drops middle names: "Naveen Shekhar Mishra" in Assign To is listed as "Naveen Mishra".
@pytest.mark.parametrize('listed, full, same', [
    ('Naveen Mishra', 'Naveen Shekhar Mishra', True),
    ('Karan Verma', 'Karan Raj Singh Verma', True),
    ('naveen  mishra', 'Naveen Shekhar Mishra', True),
    ('Naveen Shekhar Mishra', 'Naveen Shekhar Mishra', True),
    ('Vivek Singh', 'Vivek Singh', True),
    ('Vivek Singh', 'Vineet Singh', False),
    ('Mohd Khan', 'Mohammad Asad Khan', False),  # Mohd Tariq Khan is someone else
    ('Naveen', 'Naveen Shekhar Mishra', False),
    ('Ravi Singh', 'Ravi Pratap Singh', False),  # a Ravi Singh works here too, so the short name is not enough
    ('', 'Naveen Shekhar Mishra', False),
])
def test_sent_list_name_belongs_to_the_employee(listed, full, same):
    employees = ['Naveen Shekhar Mishra', 'Karan Raj Singh Verma', 'Vivek Singh', 'Vineet Singh', 'Mohammad Asad Khan',
                 'Mohd Tariq Khan', 'Ravi Pratap Singh', 'Ravi Singh']
    assert app_tasks.listed_as(listed, full, employees) is same


@pytest.mark.parametrize('listed, status', [('Naveen Mishra', 'duplicate'), ('Vivek Singh', 'saved')])
def test_ticket_sent_under_the_short_name_is_not_created_again(monkeypatch, tmp_path, listed, status):
    from backend.app_assign import SentTicket
    monkeypatch.setattr(app_tasks, 'load_form', lambda: {'employees': ['Naveen Shekhar Mishra', 'Vivek Singh']})
    creator, _ = stub_tabs(monkeypatch, tmp_path, [GOOD])
    d = draft(assignTo='Naveen Shekhar Mishra')
    sent = [SentTicket(ticket='ASPL-173449', description=d.description, assignedTo=listed)]
    [result] = create(creator, [d], known=sent, match_assignee=True)
    assert result['status'] == status


def test_assignee_check_ignores_case_and_spacing(monkeypatch, tmp_path):
    # Settings saved the name as "vineet kukreti"; the fill ticks ACE's "Vineet Kukreti" (case-insensitive), so the
    # check must not report assignTo as not kept.
    monkeypatch.setattr(app_tasks, 'RUNTIME', tmp_path)
    monkeypatch.setattr(app_tasks, 'setting', lambda name, default=None, **kw: 'vineet  kukreti')
    creator, d = app_tasks.TaskCreator(session=None), draft()
    actual = {**app_tasks.expected_values(d), 'targetDisplay': None}
    assert creator.differences({**actual, 'assigned': ['Vineet Kukreti']}, d) == []
    assert creator.differences({**actual, 'assigned': ['Vineet Kukreti', 'Gaurav Bagouli']}, d) == ['assignTo']
    assert creator.differences({**actual, 'assigned': ['Gaurav Bagouli']}, d) == ['assignTo']
    assert creator.differences({**actual, 'assigned': []}, d) == ['assignTo']
