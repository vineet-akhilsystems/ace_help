import asyncio
from datetime import date
from playwright.async_api import async_playwright
from backend.app_models import DayPlan, Task
from backend.app_timesheet import Timesheets


HTML = '''<!doctype html><html><body>
<input id="ctl00_ContentPlaceHolder1_RadReportDate" />
<textarea id="ctl00_ContentPlaceHolder1_txtTaskDescription"></textarea>
<button id="ctl00_ContentPlaceHolder1_btnAdd">Add Row</button>
<button id="ctl00_ContentPlaceHolder1_btnSave">Save</button>
<table id="ctl00_ContentPlaceHolder1_gvEntries"><tr>
<th>Sno</th><th>Name of Client</th><th>Task Name</th><th>Module</th><th>Work Place</th>
<th>Task Description (Max. 500 Character)</th><th>Start Time (HH:MM)</th><th>End Time (HH:MM)</th>
<th>Total Hours</th><th>Edit</th><th>Remove</th></tr>
<tr id="placeholder"><td>1</td><td></td><td></td><td></td><td></td><td></td><td></td><td></td><td></td><td>Edit</td><td>Remove</td></tr></table>
<script>
const selected = {}, dates = {};
const prefix = 'ctl00_ContentPlaceHolder1_';
// Like ACE, some option texts carry stray spaces ('Cloud LIS '); findItemByText matches exactly.
const ITEMS = ['Augastam (New Product)', 'New Requirement', 'Augastam ai', 'Office', 'Home', 'Cloud LIS ',
  'Akhil HR', 'Conduct Interview', 'Recruitment', ' Dup', 'Dup '];
window.$find = id => ({
  findItemByText(text) {
    return ITEMS.includes(text) ? {select(){selected[id]=text;}} : null;
  },
  get_items() {
    return {get_count(){return ITEMS.length;},
            getItem(i){return {get_text(){return ITEMS[i];}, select(){selected[id]=ITEMS[i];}};}};
  },
  get_selectedItem(){return selected[id] ? {get_text(){return selected[id];}} : null;},
  set_selectedDate(date){dates[id]=date;},
  get_selectedDate(){return dates[id] || null;}
});
document.getElementById(prefix+'btnAdd').onclick = () => {
  document.getElementById('placeholder')?.remove();
  const time = suffix => {const d=dates[prefix+suffix]; return `${String(d.getHours()).padStart(2,'0')}:${String(d.getMinutes()).padStart(2,'0')}`;};
  const row = document.createElement('tr');
  const cells = [String(document.querySelectorAll('#'+prefix+'gvEntries tr').length),
    selected[prefix+'ddlClientName'], selected[prefix+'ddlTaskName'], selected[prefix+'ddlModule'],
    selected[prefix+'ddlWorkPlace'], document.getElementById(prefix+'txtTaskDescription').value,
    time('RadTimeFrom'), time('RadTimeEnd'), '04:45', 'Edit', 'Remove'];
  cells.forEach(value => {const cell=document.createElement('td');cell.textContent=value;row.appendChild(cell);});
  document.getElementById(prefix+'gvEntries').appendChild(row);
};
</script></body></html>'''


def injected_html(removable=True, link=True):
    """The fake day, plus two unsaved zero rows (hdnRowId 0) and one saved zero row (hdnRowId 697281)."""
    def row(n, row_id):
        remove = ("this.closest('tr').remove()" if removable else '')
        return (f'<tr><td><input type="hidden" id="ctl00_ContentPlaceHolder1_gvEntries_ctl0{n}_hdnRowId" value="{row_id}">{n}</td>'
                '<td>Augastam (New Product)</td><td>Task</td><td>Augastam ai</td><td>Office</td><td>"ASPL-175450"</td>'
                '<td>9:57PM</td><td>9:57PM</td><td>00:00</td><td>Edit</td>'
                f'<td><a id="ctl00_ContentPlaceHolder1_gvEntries_ctl0{n}_lbtnRemove" href="#" '
                f'onclick="{remove}; return false;">Remove</a></td></tr>')
    rows = row(2, 0) + row(3, 697281) + row(4, 0)
    if not link:
        rows = rows.replace('_lbtnRemove', '_nolink')
    return HTML.replace('<tr id="placeholder">', rows + '<tr id="placeholder">')


class FakeSession:
    def __init__(self, page):
        self.page = page
        self.lock = asyncio.Lock()

    async def open(self, path):
        return self.page

    async def background(self, path):
        return self.page

    async def is_login(self, page):
        return False


def sample():
    return DayPlan(date=date(2026, 9, 23), workplace='Office', totalHours='09:15',
                   tasks=[Task(description='First task.', start='09:45', end='14:30'),
                   Task(description='Second task.', start='14:30', end='19:00')])


async def run_fixture(tmp_path, monkeypatch):
    import backend.app_timesheet as module
    monkeypatch.setattr(module, 'RUNTIME', tmp_path)
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        page = await browser.new_page()
        await page.set_content(HTML)
        portal = Timesheets(FakeSession(page))
        plan = sample()
        first = await portal.fill([plan])
        assert first['days'][0]['status'] == 'filled'
        assert len(first['days'][0]['gridRows']) == 2
        assert await page.locator('#ctl00_ContentPlaceHolder1_btnSave').count() == 1
        again = await portal.fill([plan])
        assert again['days'][0]['status'] == 'filled'
        assert len(await portal.grid(page)) == 2
        assert (tmp_path / 'audit.jsonl').is_file()
        assert list(tmp_path.glob('*.png'))
        await browser.close()


def test_fill_and_retry_do_not_duplicate_rows(tmp_path, monkeypatch):
    asyncio.run(run_fixture(tmp_path, monkeypatch))


async def run_existing(tmp_path, monkeypatch):
    import backend.app_timesheet as module
    monkeypatch.setattr(module, 'RUNTIME', tmp_path)
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        session = TabSession(browser)
        fresh = session.open

        async def open_saved_day(path):
            page = await fresh(path)
            await page.evaluate('''() => {
                const row=document.querySelector('#placeholder');
                row.children[1].textContent='Existing client';
            }''')
            return page

        session.open = open_saved_day
        portal = Timesheets(session)
        result = await portal.fill([sample()])
        assert result['days'][0]['status'] == 'skipped'
        assert len(result['days'][0]['gridRows']) == 1
        # The day stays open for the user to check; a repeat click swaps the tab.
        assert not session.opened[0].is_closed() and 'differ' in result['days'][0]['message']
        again = await portal.fill([sample()])
        assert again['days'][0]['status'] == 'skipped'
        assert session.opened[0].is_closed() and not session.opened[1].is_closed()
        await browser.close()


def test_existing_entries_are_skipped(tmp_path, monkeypatch):
    asyncio.run(run_existing(tmp_path, monkeypatch))


async def run_partial(tmp_path, monkeypatch):
    import backend.app_timesheet as module
    monkeypatch.setattr(module, 'RUNTIME', tmp_path)
    original = module.set_widget
    failure = {'raised': False}

    async def fail_once(page, suffix, value, kind='combo'):
        if suffix == 'ddlClientName' and not failure['raised'] and await page.locator(
                '#placeholder').count() == 0:
            failure['raised'] = True
            raise module.PortalError('Injected interruption after first row.')
        return await original(page, suffix, value, kind)

    monkeypatch.setattr(module, 'set_widget', fail_once)
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        page = await browser.new_page()
        await page.set_content(HTML)
        portal = Timesheets(FakeSession(page))
        first = await portal.fill([sample()])
        assert first['days'][0]['status'] == 'interrupted'
        assert len(await portal.grid(page)) == 1
        second = await portal.fill([sample()])
        assert second['days'][0]['status'] == 'filled'
        assert len(await portal.grid(page)) == 2
        await browser.close()


def test_partial_draft_resumes_without_duplicates(tmp_path, monkeypatch):
    asyncio.run(run_partial(tmp_path, monkeypatch))


class TabSession(FakeSession):
    """Opens a fresh tab per call, like the real Session."""
    def __init__(self, browser):
        super().__init__(None)
        self.browser = browser
        self.opened = []

    async def open(self, path):
        page = await self.browser.new_page()
        await page.set_content(HTML)
        self.opened.append(page)
        return page


async def run_rebuild(tmp_path, monkeypatch):
    import backend.app_timesheet as module
    monkeypatch.setattr(module, 'RUNTIME', tmp_path)
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        session = TabSession(browser)
        portal = Timesheets(session)
        first = await portal.fill([sample()])
        assert first['days'][0]['status'] == 'filled'
        # User closes the unsaved draft tab: retry rebuilds instead of blocking.
        await session.opened[0].close()
        again = await portal.fill([sample()])
        assert again['days'][0]['status'] == 'filled', again
        assert len(session.opened) == 2 and len(again['days'][0]['gridRows']) == 2
        # Same plan again reuses the open draft: no extra tab, no duplicate rows.
        same = await portal.fill([sample()])
        assert same['days'][0]['status'] == 'filled' and len(session.opened) == 2
        assert len(await portal.grid(session.opened[1])) == 2
        # Edited plan replaces the old unsaved draft tab.
        edited = sample()
        edited.tasks[0].description = 'Edited first task.'
        changed = await portal.fill([edited])
        assert changed['days'][0]['status'] == 'filled', changed
        assert session.opened[1].is_closed() and len(session.opened) == 3
        assert changed['days'][0]['gridRows'][0]['description'] == 'Edited first task.'
        await browser.close()


def test_closed_or_edited_draft_is_rebuilt(tmp_path, monkeypatch):
    asyncio.run(run_rebuild(tmp_path, monkeypatch))


async def run_stale_draft(tmp_path, monkeypatch):
    import backend.app_timesheet as module
    monkeypatch.setattr(module, 'RUNTIME', tmp_path)
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        session = TabSession(browser)
        portal = Timesheets(session)
        assert (await portal.fill([sample()]))['days'][0]['status'] == 'filled'
        draft = session.opened[0]
        # ACE's "New" button empties the unsaved grid but keeps the date: refill the same tab.
        await draft.evaluate('''() => document.querySelectorAll(
            '#ctl00_ContentPlaceHolder1_gvEntries tr').forEach(r => r.querySelector('td') && r.remove())''')
        cleared = await portal.fill([sample()])
        assert cleared['days'][0]['status'] == 'filled', cleared
        assert len(session.opened) == 1 and len(await portal.grid(draft)) == 2
        # After Save, ACE moves the tab to another date: read the day from a fresh page.
        await draft.evaluate("() => $find('ctl00_ContentPlaceHolder1_RadReportDate').set_selectedDate(new Date(2000, 0, 1))")
        moved = await portal.fill([sample()])
        assert moved['days'][0]['status'] == 'filled', moved
        assert len(session.opened) == 2 and not draft.is_closed()
        assert len(await portal.grid(draft)) == 2 and len(await portal.grid(session.opened[1])) == 2
        await browser.close()


def test_cleared_or_moved_draft_recovers(tmp_path, monkeypatch):
    asyncio.run(run_stale_draft(tmp_path, monkeypatch))


def test_interrupted_day_does_not_block_later_days(tmp_path, monkeypatch):
    import backend.app_timesheet as module
    monkeypatch.setattr(module, 'RUNTIME', tmp_path)
    portal = Timesheets(FakeSession(None))
    plans = [sample().model_copy(update={'date': date(2026, 9, day)}) for day in (2, 3)]
    attempted = []

    async def fill_one(plan, save=False):
        attempted.append(plan.date)
        return {'date': plan.date.isoformat(),
                'status': 'interrupted' if plan.date.day == 2 else 'filled'}

    portal.fill_one = fill_one
    result = asyncio.run(portal.fill(plans))
    assert attempted == [plan.date for plan in plans]
    assert [day['status'] for day in result['days']] == ['interrupted', 'filled']
    assert result['notStarted'] == []


async def run_injected(tmp_path, monkeypatch, removable, link=True):
    import backend.app_timesheet as module
    monkeypatch.setattr(module, 'RUNTIME', tmp_path)
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        page = await browser.new_page()
        await page.set_content(injected_html(removable, link))
        portal = Timesheets(FakeSession(page))
        result = (await portal.fill([sample()]))['days'][0]
        ids = await page.locator('[id$="_hdnRowId"]').evaluate_all('els => els.map(e => e.value)')
        grid = await portal.grid(page)
        await browser.close()
        return result, ids, grid


def test_only_unsaved_zero_rows_are_removed(tmp_path, monkeypatch):
    result, ids, grid = asyncio.run(run_injected(tmp_path, monkeypatch, True))
    assert result['status'] == 'filled', result
    assert ids == ['697281'] and len(grid) == 2


def test_injected_row_that_will_not_go_stops(tmp_path, monkeypatch):
    result, ids, grid = asyncio.run(asyncio.wait_for(run_injected(tmp_path, monkeypatch, False), 20))
    assert result['status'] == 'interrupted' and 'zero-length' in result['message']
    assert len(grid) == 2


def test_zero_row_without_remove_link_says_so(tmp_path, monkeypatch):
    result, ids, grid = asyncio.run(asyncio.wait_for(run_injected(tmp_path, monkeypatch, True, link=False), 20))
    assert result['status'] == 'interrupted' and 'without a Remove link' in result['message']
    assert 'kept a zero-length row after Remove' not in result['message']


def save_script(drop_last=False, inject_zero=False):
    """What the fake Save does: every data row gets a saved hdnRowId, like ACE after a real Save."""
    return '''([dropLast, injectZero]) => {
        const grid = document.getElementById('ctl00_ContentPlaceHolder1_gvEntries');
        document.getElementById('ctl00_ContentPlaceHolder1_btnSave').onclick = () => {
            if (dropLast) { const rows = grid.querySelectorAll('tr'); rows[rows.length - 1].remove(); }
            Array.from(grid.querySelectorAll('tr')).filter(r => r.querySelector('td') && r.id !== 'placeholder')
                .forEach((r, n) => {
                    if (r.querySelector('[id$="_hdnRowId"]')) return;
                    const input = document.createElement('input');
                    input.type = 'hidden'; input.id = 'ctl00_ContentPlaceHolder1_gvEntries_ctl0' + (n + 9) + '_hdnRowId';
                    input.value = String(n + 1000);
                    r.children[0].prepend(input);
                });
            if (injectZero) {
                const row = document.createElement('tr');
                ['<input type="hidden" id="ctl00_ContentPlaceHolder1_gvEntries_ctl99_hdnRowId" value="0">5', 'Augastam (New Product)',
                 'Task', 'Augastam ai', 'Office', 'x', '9:57PM', '9:57PM', '00:00', 'Edit', 'Remove']
                    .forEach(value => { const cell = document.createElement('td'); cell.innerHTML = value; row.appendChild(cell); });
                grid.appendChild(row);
            }
        };
    }''', [drop_last, inject_zero]


async def run_save(tmp_path, monkeypatch, html=HTML, drop_last=False, inject_zero=False, save=True, then_save=False):
    import backend.app_timesheet as module
    monkeypatch.setattr(module, 'RUNTIME', tmp_path)
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        page = await browser.new_page()
        await page.set_content(html)
        script, args = save_script(drop_last, inject_zero)
        await page.evaluate(script, args)
        portal = Timesheets(FakeSession(page))
        results = [(await portal.fill([sample()], save=save))['days'][0]]
        if then_save:
            results.append((await portal.fill([sample()], save=True))['days'][0])
        ids = await page.locator('[id$="_hdnRowId"]').evaluate_all('els => els.map(e => e.value)')
        grid = await portal.grid(page)
        await browser.close()
    audit = (tmp_path / 'audit.jsonl').read_text(encoding='utf-8').splitlines()
    import json
    return results, ids, grid, [json.loads(line) for line in audit]


def test_save_clicks_save_and_confirms_rows(tmp_path, monkeypatch):
    (result,), ids, grid, audit = asyncio.run(run_save(tmp_path, monkeypatch))
    assert result['status'] == 'saved', result
    assert result['message'].startswith('Saved in ACE.')
    assert len(result['gridRows']) == 2 and len(grid) == 2
    events = {a['event']: a for a in audit}
    assert events['saved']['submitted'] is True and 'before_save' in events
    assert events['before_save']['submitted'] is False


def test_without_save_nothing_is_saved(tmp_path, monkeypatch):
    (result,), ids, grid, audit = asyncio.run(run_save(tmp_path, monkeypatch, save=False))
    assert result['status'] == 'filled', result
    assert not {'saved', 'before_save'} & {a['event'] for a in audit}
    assert not any(1000 <= int(i) < 2000 for i in ids)


def test_unconfirmed_when_ace_drops_a_row(tmp_path, monkeypatch):
    (result,), ids, grid, audit = asyncio.run(run_save(tmp_path, monkeypatch, drop_last=True))
    assert result['status'] == 'unconfirmed', result
    assert result['message'].startswith('Save not confirmed')
    assert any(a['event'] == 'save_unconfirmed' for a in audit)


def test_injected_rows_never_saved_when_removal_fails(tmp_path, monkeypatch):
    (result,), ids, grid, audit = asyncio.run(asyncio.wait_for(
        run_save(tmp_path, monkeypatch, html=injected_html(removable=False)), 20))
    assert result['status'] == 'interrupted', result
    assert not any(1000 <= int(i) < 2000 for i in ids)
    assert 'before_save' not in {a['event'] for a in audit}


def test_retry_saves_rows_already_in_draft(tmp_path, monkeypatch):
    results, ids, grid, audit = asyncio.run(run_save(tmp_path, monkeypatch, save=False, then_save=True))
    assert [r['status'] for r in results] == ['filled', 'saved'], results
    assert len(grid) == 2


def test_verification_ignores_injected_zero_rows(tmp_path, monkeypatch):
    (result,), ids, grid, audit = asyncio.run(run_save(tmp_path, monkeypatch, inject_zero=True))
    assert result['status'] == 'saved', result


async def run_failure_after_save(tmp_path, monkeypatch, skip_removal=False):
    import json
    import backend.app_timesheet as module
    monkeypatch.setattr(module, 'RUNTIME', tmp_path)
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        page = await browser.new_page()
        await page.set_content(injected_html() if skip_removal else HTML)
        script, args = save_script()
        await page.evaluate(script, args)
        await page.evaluate('''() => { window.saveClicks = 0; const b = document.getElementById('ctl00_ContentPlaceHolder1_btnSave');
            const run = b.onclick; b.onclick = () => { window.saveClicks++; run(); }; }''')
        session = FakeSession(page)

        async def broken(path):
            raise module.PortalError('boom')

        session.background = broken
        portal = Timesheets(session)
        if skip_removal:
            async def keep(*args):
                return 0
            portal.remove_injected = keep
        first = (await portal.fill([sample()], save=True))['days'][0]
        clicks = await page.evaluate('window.saveClicks')
        retry = (await portal.fill([sample()], save=True))['days'][0]
        clicks_after_retry = await page.evaluate('window.saveClicks')
        draft_kept = '2026-09-23' in portal.drafts
        await browser.close()
    audit = [json.loads(l) for l in (tmp_path / 'audit.jsonl').read_text(encoding='utf-8').splitlines()]
    return first, retry, clicks, clicks_after_retry, draft_kept, audit


def test_failure_after_save_is_unconfirmed_and_never_saves_twice(tmp_path, monkeypatch):
    first, retry, clicks, after_retry, draft_kept, audit = asyncio.run(run_failure_after_save(tmp_path, monkeypatch))
    assert first['status'] == 'unconfirmed', first
    assert first['message'] == 'Save not confirmed: ACE could not be re-read after Save. Check the date in ACE.'
    assert len(first['gridRows']) == 2 and first['screenshotUrl']
    assert any(a['event'] == 'save_unconfirmed' and a['submitted'] is True for a in audit)
    assert clicks == 1 and after_retry == 1 and not draft_kept
    assert retry['status'] == 'skipped'


def test_zero_row_still_present_blocks_save(tmp_path, monkeypatch):
    first, retry, clicks, after_retry, draft_kept, audit = asyncio.run(
        run_failure_after_save(tmp_path, monkeypatch, skip_removal=True))
    assert first['status'] == 'filled' and 'zero-length row' in first['message'], first
    assert clicks == 0 and 'before_save' not in {a['event'] for a in audit}


def test_saved_zero_row_does_not_block_save(tmp_path, monkeypatch):
    (result,), ids, grid, audit = asyncio.run(run_save(tmp_path, monkeypatch, html=injected_html()))
    assert result['status'] == 'saved', result
    assert '697281' in ids


async def run_already_saved(tmp_path, monkeypatch):
    import backend.app_timesheet as module
    monkeypatch.setattr(module, 'RUNTIME', tmp_path)
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        page = await browser.new_page()
        await page.set_content(HTML)
        script, args = save_script()
        await page.evaluate(script, args)
        portal = Timesheets(FakeSession(page))
        first = (await portal.fill([sample()]))['days'][0]
        # The user clicks Save in ACE themselves; the draft tab stays on the date.
        await page.evaluate("() => document.getElementById('ctl00_ContentPlaceHolder1_btnSave').click()")
        await page.evaluate('''() => { window.saveClicks = 0; const b = document.getElementById('ctl00_ContentPlaceHolder1_btnSave');
            const run = b.onclick; b.onclick = () => { window.saveClicks++; run(); }; }''')
        second = (await portal.fill([sample()], save=True))['days'][0]
        clicks = await page.evaluate('window.saveClicks')
        await browser.close()
    return first, second, clicks


def test_rows_already_saved_are_not_saved_again(tmp_path, monkeypatch):
    first, second, clicks = asyncio.run(run_already_saved(tmp_path, monkeypatch))
    assert first['status'] == 'filled'
    assert second['status'] == 'skipped', second
    assert second['message'] == 'These rows are already saved in ACE, so Save was not clicked again.'
    assert clicks == 0


class SaveTabSession(TabSession):
    """A fresh tab per open() with a counting Save button; background() reads a different, empty tab."""
    def __init__(self, browser):
        super().__init__(browser)
        self.reads = []

    async def open(self, path):
        page = await super().open(path)
        script, args = save_script()
        await page.evaluate(script, args)
        await page.evaluate('''() => { window.saveClicks = 0; const b = document.getElementById('ctl00_ContentPlaceHolder1_btnSave');
            const run = b.onclick; b.onclick = () => { window.saveClicks++; run(); }; }''')
        return page

    async def background(self, path):
        page = await self.browser.new_page()
        await page.set_content(HTML)
        self.reads.append(page)
        return page


async def run_unconfirmed_tabs(tmp_path, monkeypatch, plans, retry=False):
    import backend.app_timesheet as module
    monkeypatch.setattr(module, 'RUNTIME', tmp_path)
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        session = SaveTabSession(browser)
        portal = Timesheets(session)
        results = (await portal.fill(plans, save=True))['days']
        if retry:
            results += (await portal.fill(plans, save=True))['days']
        clicks = [await p.evaluate('window.saveClicks') for p in session.opened]
        reads_closed = all(p.is_closed() for p in session.reads)
        await browser.close()
    return results, clicks, reads_closed


def test_confirm_read_uses_its_own_page(tmp_path, monkeypatch):
    results, clicks, reads_closed = asyncio.run(run_unconfirmed_tabs(tmp_path, monkeypatch, [sample()]))
    assert results[0]['status'] == 'unconfirmed', results
    assert results[0]['message'].startswith('Save not confirmed: ACE shows 0 of 2 rows')
    assert clicks == [1] and reads_closed


def test_unconfirmed_date_is_never_saved_again(tmp_path, monkeypatch):
    results, clicks, _ = asyncio.run(run_unconfirmed_tabs(tmp_path, monkeypatch, [sample()], retry=True))
    assert [r['status'] for r in results] == ['unconfirmed', 'filled'], results
    assert results[1]['message'] == ('An earlier Save for this date was not confirmed, so the app did not click Save '
                                     'again. Check the date in ACE and save it yourself if needed.')
    assert clicks == [1, 0]


def test_days_after_an_unconfirmed_save_are_not_saved(tmp_path, monkeypatch):
    plans = [sample(), sample().model_copy(update={'date': date(2026, 9, 24)})]
    results, clicks, _ = asyncio.run(run_unconfirmed_tabs(tmp_path, monkeypatch, plans))
    assert [r['status'] for r in results] == ['unconfirmed', 'filled'], results
    assert results[1]['message'] == ("Not saved: an earlier day's Save could not be confirmed. "
                                     'Check ACE, then save this day yourself.')
    assert clicks == [1, 0]


def test_timesheet_autosave_setting(monkeypatch):
    from backend.config import timesheet_autosave
    monkeypatch.delenv('ACE_TIMESHEET_AUTOSAVE', raising=False)
    monkeypatch.setattr('backend.config.FILE_ENV', {})
    assert timesheet_autosave() is False
    for value in ('1', 'TRUE', 'yes', 'on'):
        monkeypatch.setenv('ACE_TIMESHEET_AUTOSAVE', value)
        assert timesheet_autosave() is True, value
    for value in ('0', 'off', ''):
        monkeypatch.setenv('ACE_TIMESHEET_AUTOSAVE', value)
        assert timesheet_autosave() is False, value


TICKETS_HTML = '''<!doctype html><html><body>
<input type="submit" id="ctl00_ContentPlaceHolder1_Tasks1_btnSent" value="Assigned" />
<input type="text" id="ctl00_ContentPlaceHolder1_Tasks1_AssignedFromDate" />
<input type="text" id="ctl00_ContentPlaceHolder1_Tasks1_AssignedToDate" />
<input type="submit" id="ctl00_ContentPlaceHolder1_Tasks1_btnSearch" value="Search" />
<table id="ctl00_ContentPlaceHolder1_Tasks1_gvTasks">
  <tr>
    <th>Ticket No</th><th>Client Name</th><th>Module Name</th><th>Task Type</th>
    <th>AMC DueDate</th><th>InSupport</th><th>Status</th><th>Priority</th>
    <th>ASPL Priority</th><th>Task Description</th><th>Assigned By</th>
  </tr>
  <tr>
    <td>ASPL-169999</td><td>Augastam (New Product)</td><td>Augastam ai</td><td>Bug</td>
    <td></td><td></td><td>Open</td><td>High</td><td></td><td>First task description</td><td>User</td>
  </tr>
  <tr>
    <td>ASPL-168271</td><td>Augastam (New Product)</td><td>Augastam ai</td><td>Change/Enhancement</td>
    <td></td><td></td><td>Working</td><td>Medium</td><td></td><td>Second task description</td><td>User</td>
  </tr>
  <tr>
    <td><span>1</span></td><td><a id="page2link" href="javascript:__doPostBack('ctl00$ContentPlaceHolder1$Tasks1$gvTasks','Page$2')">2</a></td>
  </tr>
</table>
<script>
const dates = {};
window.$find = id => ({
  set_selectedDate(d){ dates[id] = d; },
  get_selectedDate(){ return dates[id] || null; }
});
document.getElementById('page2link').onclick = e => {
  e.preventDefault();
  const table = document.getElementById('ctl00_ContentPlaceHolder1_Tasks1_gvTasks');
  table.innerHTML = `
    <tr>
      <th>Ticket No</th><th>Client Name</th><th>Module Name</th><th>Task Type</th>
      <th>AMC DueDate</th><th>InSupport</th><th>Status</th><th>Priority</th>
      <th>ASPL Priority</th><th>Task Description</th><th>Assigned By</th>
    </tr>
    <tr>
      <td>ASPL-168271</td><td>Augastam (New Product)</td><td>Augastam ai</td><td>Change/Enhancement</td>
      <td></td><td></td><td>Completed</td><td>Medium</td><td></td><td>Second task completed</td><td>User</td>
    </tr>
    <tr>
      <td>ASPL-166971</td><td>Augastam (New Product)</td><td>Augastam ai</td><td>New Requirement</td>
      <td></td><td></td><td>Open</td><td>High</td><td></td><td>Third task description</td><td>User</td>
    </tr>
    <tr>
      <td><a href="javascript:__doPostBack('ctl00$ContentPlaceHolder1$Tasks1$gvTasks','Page$1')">1</a></td><td><span>2</span></td>
    </tr>
  `;
};
</script></body></html>'''


async def run_tickets_pagination(monkeypatch):
    import backend.app_timesheet as module
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        page = await browser.new_page()
        # Route TaskPageN.aspx to avoid real network wait
        await page.route('**/TaskPageN.aspx', lambda route: route.fulfill(status=200, body='OK'))
        await page.set_content(TICKETS_HTML)
        portal = Timesheets(FakeSession(page))
        tickets = await portal.tickets()
        assert len(tickets) == 3
        ticket_map = {t.ticket: t for t in tickets}
        assert 'ASPL-169999' in ticket_map
        assert 'ASPL-168271' in ticket_map
        assert 'ASPL-166971' in ticket_map
        assert ticket_map['ASPL-169999'].status == 'Open'
        assert ticket_map['ASPL-166971'].status == 'Open'
        # Deduplicated ASPL-168271 should be present
        assert ticket_map['ASPL-168271'].ticket == 'ASPL-168271'
        assert portal.ticket_cache == tickets
        await browser.close()


def test_tickets_pagination(monkeypatch):
    asyncio.run(run_tickets_pagination(monkeypatch))


async def run_background_reuse():
    from backend.app_session import Session
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        session = Session()
        session.context = await browser.new_context()
        session.reader, session.reader_context = browser, await browser.new_context()
        session.base = 'about:'
        draft = await session.context.new_page()
        first = await session.background('blank')
        second = await session.background('blank')
        third = await session.background('blank')
        assert first is second is third and session.reader_context.pages == [first]
        # The window the user reviews keeps only the draft tab.
        assert session.context.pages == [draft]
        await browser.close()


def test_status_polling_stays_out_of_the_visible_window():
    asyncio.run(run_background_reuse())


def own_fields_plan(**fields):
    return DayPlan(date=date(2026, 9, 23), workplace='Office', totalHours='09:15',
                   tasks=[Task(description='First task.', start='09:45', end='14:30', **fields),
                          Task(description='Second task.', start='14:30', end='19:00', **fields)])


async def run_own_fields(tmp_path, monkeypatch, plan):
    import backend.app_timesheet as module
    monkeypatch.setattr(module, 'RUNTIME', tmp_path)
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        page = await browser.new_page()
        await page.set_content(HTML)
        result = (await Timesheets(FakeSession(page)).fill([plan]))['days'][0]
        selected = await page.evaluate("() => selected")
        await browser.close()
    return result, selected


def test_persons_own_client_task_name_and_module_are_filled(tmp_path, monkeypatch):
    plan = own_fields_plan(client='Akhil HR', taskName='Conduct Interview', module='Recruitment')
    result, selected = asyncio.run(run_own_fields(tmp_path, monkeypatch, plan))
    assert result['status'] == 'filled', result
    prefix = 'ctl00_ContentPlaceHolder1_'
    assert (selected[prefix + 'ddlClientName'], selected[prefix + 'ddlTaskName'], selected[prefix + 'ddlModule']) == (
        'Akhil HR', 'Conduct Interview', 'Recruitment')
    assert [(r['client'], r['taskName'], r['module']) for r in result['gridRows']] == [
        ('Akhil HR', 'Conduct Interview', 'Recruitment')] * 2


def test_option_with_stray_spaces_in_ace_is_still_picked(tmp_path, monkeypatch):
    result, selected = asyncio.run(run_own_fields(tmp_path, monkeypatch, own_fields_plan(client='Cloud LIS')))
    assert result['status'] == 'filled', result
    assert selected['ctl00_ContentPlaceHolder1_ddlClientName'] == 'Cloud LIS '


async def run_set_widget(value):
    from backend.app_timesheet import set_widget
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        page = await browser.new_page()
        await page.set_content(HTML)
        try:
            await set_widget(page, 'ddlClientName', value)
        finally:
            await browser.close()


def test_unknown_or_ambiguous_option_is_refused():
    import pytest
    with pytest.raises(Exception, match='ACE option unavailable: Nobody'):
        asyncio.run(run_set_widget('Nobody'))
    with pytest.raises(Exception, match='ambiguous'):
        asyncio.run(run_set_widget('Dup'))
