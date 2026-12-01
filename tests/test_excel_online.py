"""The Excel Online writer against a small page that behaves like its grid. Enter in the Name Box selects the cell, but
the Name Box often keeps the keyboard (measured on a Mac: 17 of 20 times), so typing would land there, not in the cell."""
import asyncio
import pytest
from playwright.async_api import async_playwright
from backend.services.excel_online import ExcelOnline

PAGE = '''<!doctype html><body><input id="FormulaBar-NameBox-input"><div id="formulaBarTextDivId"></div>
<div id="gridKeyboardContentEditable_textElement" tabindex="0">grid</div><script>
const opts = OPTIONS;
const box = document.getElementById('FormulaBar-NameBox-input'), bar = document.getElementById('formulaBarTextDivId'),
      grid = document.getElementById('gridKeyboardContentEditable_textElement');
const cells = {D203: 'Wrong mode shown', K203: '', K204: ''};
let at = 'A1', typing = null; window.cells = cells; window.inBox = 0;
const show = () => { bar.textContent = typing ?? cells[at] ?? ''; };
if (opts.refuses) grid.addEventListener('focus', () => box.focus());
box.addEventListener('keydown', e => {
  if (e.key.length === 1) window.inBox++;
  if (e.key !== 'Enter' || !/![A-Z]+\\d+$/.test(box.value)) return;
  at = box.value.split('!').pop(); box.value = at; show();
  if (opts.handsOver) grid.focus();
});
grid.addEventListener('keydown', e => {
  if (e.key === 'Escape') typing = null;
  else if (e.key === 'Enter') { if (typing !== null) cells[at] = typing; typing = null; at = at[0] + (+at.slice(1) + 1); box.value = at; }
  else if (e.key.length === 1) typing = (typing ?? '') + (opts.garbles ? '#' : e.key);
  show();
});
</script></body>'''


def write(**opts):
    async def run():
        async with async_playwright() as driver:
            browser = await driver.chromium.launch(channel='chrome')
            page = await browser.new_page()
            import json
            await page.set_content(PAGE.replace('OPTIONS', json.dumps(opts)))
            result = await ExcelOnline()._write_one(page, page.main_frame, 'Bug List', {
                'cell': 'K203', 'value': 'ASPL-175883', 'checks': {'D203': 'Wrong mode shown'}})
            state = await page.evaluate('[cells.K203, cells.K204, inBox]')
            await browser.close()
            return result, state
    return asyncio.run(run())


@pytest.mark.parametrize('hands_over', [True, False])
def test_number_is_typed_into_the_cell_whoever_has_the_keyboard(hands_over):
    result, state = write(handsOver=hands_over)
    assert (result['status'], state) == ('written', ['ASPL-175883', '', 0])


def test_nothing_is_typed_when_the_grid_cannot_take_the_keyboard():
    result, state = write(refuses=True)
    assert result['status'] == 'failed' and 'typing' in result['detail'] and state == ['', '', 0]


def test_wrong_text_in_the_cell_is_cancelled_instead_of_entered():
    result, state = write(handsOver=True, garbles=True)
    assert result['status'] == 'failed' and state == ['', '', 0]
