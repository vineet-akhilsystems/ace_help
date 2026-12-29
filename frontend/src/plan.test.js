import {describe,it,expect} from 'vitest';
import {aceFieldIssues, firstPick, pickOptions} from './plan';
import {total,validation,tagTask,taskIssues,adjustLongDay,snapOption,ticketlessRows,applyTicketLinks,ideaNotes,markDone,completionIssues,aceTask,groupIssues,syncStatusNote,STATUS_NOTES,stillInProgress,autoMarkDone,backToTimesheet,guidelineHints} from './plan';
describe('shift window',()=>{
  const day=(start,end)=>[{date:'2026-09-23',tasks:[{description:'Work',start,end}]}];
  it('accepts 08:45 and rejects 09:45 for the 9 am shift',()=>{
    expect(validation(day('08:45','18:00'),[525,540])).toEqual([]);
    expect(validation(day('09:45','19:00'),[525,540])).toEqual(['2026-09-23: Start between 08:45 and 09:00.']);
  });
  it('keeps the 10 am window by default',()=>{
    expect(validation(day('08:45','18:00'))).toEqual(['2026-09-23: Start between 09:45 and 10:00.']);
    expect(validation(day('09:45','19:00'))).toEqual([]);
  });
});
describe('editable preview validation',()=>{
  const tasks=[{description:'Work',start:'09:45',end:'14:30'},{description:'More work',start:'14:30',end:'19:00'}];
  it('computes the displayed total',()=>expect(total(tasks)).toBe('09:15'));
  it('accepts a valid contiguous day',()=>expect(validation([{date:'2026-09-23',tasks}])).toEqual([]));
  it('blocks gaps',()=>expect(validation([{date:'2026-09-23',tasks:[tasks[0],{...tasks[1],start:'14:31'}]}])).toHaveLength(1));
  it('blocks empty descriptions and invalid end times',()=>expect(validation([{date:'2026-09-23',tasks:[{description:'',start:'09:45',end:'20:00'}]}]).length).toBeGreaterThan(1));
  it('removes ticket prefixes together with the suggestion',()=>expect(tagTask({description:'[ASPL-169999] Fixed issue.',ticket:'ASPL-169999'},'')).toMatchObject({description:'Fixed issue.',ticket:null}));
  it('reserves description room for ticket prefix',()=>expect(tagTask({description:'x'.repeat(500)},'ASPL-169999').description.length).toBe(500));
  it('blocks a selected ticket when its prefix was removed',()=>expect(validation([{date:'2026-09-23',tasks:[{description:'Unprefixed',ticket:'ASPL-169999',start:'09:45',end:'19:00'}]}])).toHaveLength(1));
  it('accepts a 9-hour day and rejects 9:30',()=>{
    expect(validation([{date:'2026-09-23',tasks:[{description:'Work',start:'09:45',end:'18:45'}]}])).toEqual([]);
    expect(validation([{date:'2026-09-23',tasks:[{description:'Work',start:'09:45',end:'19:15'}]}])).toHaveLength(1);
  });
  it('adjusts an existing 9:30 plan without changing earlier rows',()=>{
    const old={date:'2026-09-15',totalHours:'09:30',tasks:[
      {description:'First',start:'09:45',end:'14:30'},
      {description:'Last',start:'14:30',end:'19:15'}]};
    const fixed=adjustLongDay(old);
    expect(fixed.tasks[0]).toEqual(old.tasks[0]);
    expect(fixed.tasks[1].end).toBe('19:00');
    expect(fixed.totalHours).toBe('09:15');
    expect(validation([fixed])).toEqual([]);
  });
});

it('task drafts need every required ACE field and exact options', () => {
  const options = {taskType:['Bug'], priority:['High'], client:['Aster RV Hospital'], module:['EMR'], frdNature:['Low'], status:['Open']};
  const good = {taskType:'Bug', priority:'High', client:'Aster RV Hospital', module:'EMR', frdNature:'', status:'Open',
    targetDate:'2030-10-01T18:00', effortDays:1, keyword:'vitals', description:'d', clientRemarks:'c', employeeRemarks:'e'};
  expect(taskIssues([good], options)).toEqual([]);
  expect(taskIssues([{...good, client:'Aster RV'}], options)).toEqual(['Task 1: Client Name "Aster RV" is not an ACE option.']);
  expect(taskIssues([{...good, module:'', effortDays:0}], options)).toHaveLength(2);
  expect(taskIssues([], options)).toEqual(['Add at least one task.']);
});

it('matches ACE options that differ only in spacing or case', () => {
  const options = {taskType:['Bug'], priority:['High'], client:['Cloud LIS '], module:['Reports - Lab '], frdNature:['Low'], status:['Open']};
  expect(snapOption('cloud  lis', options.client)).toBe('Cloud LIS ');
  expect(snapOption('Cloud', options.client)).toBe('Cloud');
  const good = {taskType:'Bug', priority:'High', client:'Cloud LIS', module:'Reports - Lab', frdNature:'', status:'Open',
    targetDate:'2030-10-01T18:00', effortDays:1, keyword:'k', description:'d', clientRemarks:'c', employeeRemarks:'e'};
  expect(taskIssues([good], options)).toEqual([]);
  expect(taskIssues(Array(31).fill(good), options)[0]).toMatch(/at most 30/);
});
describe('tickets for untagged timesheet rows',()=>{
  const plan={date:'2026-10-27',tasks:[
    {description:'[ASPL-170001] Tagged work',ticket:'ASPL-170001',start:'09:45',end:'12:00'},
    {description:'Untagged work on reports',ticket:null,start:'12:00',end:'14:30'}]};
  it('lists only rows without a ticket, with their minutes',()=>
    expect(ticketlessRows([plan])).toEqual([{date:'2026-10-27',tasks:[{index:1,description:'Untagged work on reports',minutes:150}]}]));
  it('skips days where every row has a ticket',()=>
    expect(ticketlessRows([{...plan,tasks:[plan.tasks[0]]}])).toEqual([]));
  it('tags linked rows and leaves already-tagged rows alone',()=>{
    const {plans,applied}=applyTicketLinks([plan],[{date:'2026-10-27',index:1,ticket:'ASPL-170009'},
      {date:'2026-10-27',index:0,ticket:'ASPL-170010'},{date:'2026-10-28',index:0,ticket:'ASPL-170011'}]);
    expect(applied).toBe(1);
    expect(plans[0].tasks[1]).toMatchObject({ticket:'ASPL-170009',description:'[ASPL-170009] Untagged work on reports'});
    expect(plans[0].tasks[0].ticket).toBe('ASPL-170001');
  });
});
describe('tickets from ticket ideas',()=>{
  const item=(kind,title,repo='emr')=>({date:'2026-10-28',kind,title,repo,evidence:[]});
  it('condenses selected items per day and project',()=>{
    const notes=ideaNotes([item('commit','Fix vitals'),item('file changed','File changed: vitals.py'),
      item('file changed','File changed: chart.jsx'),item('folder','Folder created: reports','billing')],'Met Satyendra sir');
    const lines=notes.split('\n');
    expect(lines[1]).toBe('2026-10-28 · emr: commit: "Fix vitals"; file changed: vitals.py, chart.jsx.');
    expect(lines[2]).toBe('2026-10-28 · billing: folder: reports.');
    expect(lines[3]).toBe('Met Satyendra sir');
  });
  it('keeps select-all within the notes limit',()=>{
    const many=Array.from({length:3000},(_, i)=>item('file changed',`File changed: f${i}.py`,`repo${i%400}`));
    expect(ideaNotes(many).length).toBeLessThanOrEqual(20000);
    const oneRepo=Array.from({length:20},(_, i)=>item('file changed',`File changed: g${i}.py`));
    expect(ideaNotes(oneRepo)).toContain('g11.py (+8 more)');
  });
  it('sets the ACE status from the completed answer and blocks fill until answered',()=>{
    const statuses=['Open','Working','Completed'];
    expect(markDone({status:'Open',targetDate:'2026-10-29T18:00'},true,statuses)).toEqual({status:'Completed',done:true,targetDate:'2026-10-29T18:00'});
    expect(markDone({status:'Completed'},false,statuses)).toEqual({status:'Open',done:false});
    expect(completionIssues([{askDone:true,done:null},{askDone:true,done:false},{}])).toEqual(['Task 1: answer "Have you completed this?"']);
  });
  it('keeps the status sentence of the employee remark in step with the status',()=>{
    const statuses=['Open','Working','Completed'];
    const open = {status:'Open', employeeRemarks:'I built the alert view. '+STATUS_NOTES.open};
    const done = markDone(open,true,statuses);
    expect(done.employeeRemarks).toBe('I built the alert view. Status: completed and delivered from my side.');
    expect(markDone(done,false,statuses).employeeRemarks).toBe(open.employeeRemarks);
    expect(syncStatusNote({status:'Completed', employeeRemarks:'My own words.'}).employeeRemarks).toBe('My own words.');
  });
});
describe('selected tickets',()=>{
  it('numbers problems by the ticket position, not the selection position',()=>
    expect(taskIssues([{}],null,[3])[0]).toBe('Task 3: choose Task Type.'));
  it('sends only ACE fields',()=>
    expect(aceTask({keyword:'k',effortDays:'1.5',pick:true,existingTicket:null,outcome:{},link:{},askDone:true,done:true,linkedTicket:'x',workDate:'2026-10-21',warnings:['w']}))
      .toEqual({keyword:'k',effortDays:1.5,warnings:[]}));
});
describe('review problems',()=>{
  it('groups the same problem across tickets into ranges',()=>
    expect(groupIssues(['Task 1: choose Client Name.','Task 2: choose Client Name.','Task 3: choose Client Name.',
      'Task 5: choose Client Name.','Task 2: set Target Date.','Tick at least one ticket to create.']))
      .toEqual(['Tick at least one ticket to create.','Tasks 1–3, 5: choose Client Name.','Task 2: set Target Date.']));
});
describe('target date',()=>{
  it('flags a Target Date before now, because ACE replaces it',()=>{
    const t={taskType:'Bug',priority:'High',client:'C',module:'M',status:'Open',targetDate:'2026-10-21T18:00',effortDays:1,
      keyword:'k',description:'d',clientRemarks:'.',employeeRemarks:'.'};
    expect(taskIssues([t],null,[1],new Date(2026,9,28,23,0))).toEqual(['Task 1: Target Date must be later than now (ACE replaces a past date).']);
    expect(taskIssues([{...t,targetDate:'2026-10-29T18:00'}],null,[1],new Date(2026,9,28,23,0))).toEqual([]);
  });
});

describe('stillInProgress', () => {
  it.each([
    ['I worked on the export screen; it still needs testing by QA.', true],
    ['The change is in place, and its running interval still has to be configured.', true],
    ['I investigated the failure; the fix is pending review.', true],
    ['Not yet deployed to UAT.', true],
    ['I need to finish the report.', true],
    ['Still waiting for approval.', true],
    ['Awaiting review.', true],
    ['Work remains on the export.', true],
    ['Two items remaining.', true],
    ['Not finished.', true],
    ['Still open.', true],
    ['Still in progress.', true],
    ['Work is ongoing.', true],
    ['Remaining items to be done.', true],
    ['I worked on the login timeout bug.', true],
    ['I investigated why the OCR upload fails.', true],
    ['I started building the export screen.', true],
    ['I continued the migration.', true],
    ['I looked into the slow report.', true],
    ['I investigated the crash and fixed it.', false],
    ['I built the auto-assign worker and switched it on.', false],
    ['I fixed the label and pushed the code.', false],
    ['I worked on the export screen and shipped it.', false],
    ['The button still works after the change.', false],
    ['The layout remains responsive.', false],
    ['I fixed the remaining bugs.', false],
    ['The form needs to validate input, so I added validation.', false],
    ['I fixed the pending-approval list.', false],
  ])('%s -> %s', (text, expected) => expect(stillInProgress(text)).toBe(expected));
});
it('autoMarkDone ticks every draft and sets Completed or Open', () => {
  const out = autoMarkDone([{description:'I fixed the label.', status:'Open', employeeRemarks:`Note. ${STATUS_NOTES.open}`},
                            {description:'I worked on the report; still pending.', status:'Open', employeeRemarks:''}],
                           ['Open', 'Completed']);
  expect(out.map(t => [t.pick, t.done, t.status])).toEqual([[true, true, 'Completed'], [true, false, 'Open']]);
  expect(out[0].employeeRemarks).toBe(`Note. ${STATUS_NOTES.done}`);
});
it('backToTimesheet only when the batch has timesheet rows and every ticket came back with its number', () => {
  const row = {link:{date:'2026-12-08', index:0}}, other = {};
  expect(backToTimesheet([row, row], [{ticket:'ASPL-1'}, {ticket:'ASPL-2'}])).toBe(true);
  expect(backToTimesheet([row, other], [{ticket:'ASPL-1'}, {ticket:'ASPL-3'}])).toBe(true);
  expect(backToTimesheet([row, other], [{ticket:'ASPL-1'}, {status:'failed'}])).toBe(false);
  expect(backToTimesheet([row, row], [{ticket:'ASPL-1'}, {status:'failed'}])).toBe(false);
  expect(backToTimesheet([row, row], [{ticket:'ASPL-1'}])).toBe(false);
  expect(backToTimesheet([other], [{ticket:'ASPL-1'}])).toBe(false);
});
import {ticketOptions} from './plan';
describe('ticket choices',()=>{
  const tickets=[{ticket:'ASPL-174682',description:'I built a face recognition proof of concept based on the existing patient registration flow and checked it.',status:'Completed'},
    {ticket:'ASPL-175450',description:'Kept the clinical dashboard reachable through a public tunnel.',status:'Open'}];
  it('labels each ticket with its number, status and a short description',()=>{
    const [first,second]=ticketOptions('',tickets);
    expect(first.value).toBe('ASPL-174682');
    expect(first.label.startsWith('ASPL-174682 · Completed · I built a face recognition')).toBe(true);
    expect(first.label.length).toBeLessThanOrEqual(110);
    expect(first.label.endsWith('…')).toBe(true);
    expect(first.title).toBe(tickets[0].description);
    expect(second.label).toBe('ASPL-175450 · Open · Kept the clinical dashboard reachable through a public tunnel.');
  });
  it('keeps a chosen ticket that is not in the list, once, first',()=>{
    const options=ticketOptions('ASPL-170000',tickets);
    expect(options.map(o=>o.value)).toEqual(['ASPL-170000','ASPL-174682','ASPL-175450']);
    expect(options[0].label).toBe('ASPL-170000');
    expect(ticketOptions('ASPL-175450',tickets).map(o=>o.value)).toEqual(['ASPL-174682','ASPL-175450']);
  });
});

import {OWN_WORK, ownWorkDefaults} from './plan';
describe('ownWorkDefaults', () => {
  it('uses the person\'s client and module and keeps the rest', () => {
    expect(ownWorkDefaults()).toEqual(OWN_WORK);
    expect(ownWorkDefaults({client: 'Akhil HR', module: 'Recruitment'})).toEqual(
      {...OWN_WORK, client: 'Akhil HR', module: 'Recruitment'});
    expect(ownWorkDefaults({client: '', module: null}).client).toBe('Augastam (New Product)');
  });
});
describe('lunch gap validation',()=>{
  const row=(start,end)=>({description:'Work',start,end});
  const day=tasks=>[{date:'2026-12-01',tasks}];
  it('accepts a day with no gap',()=>expect(validation(day([row('09:45','18:45')]))).toEqual([]));
  it('accepts a 13:00-14:00 gap when rows add up to 9 hours',()=>
    expect(validation(day([row('09:45','13:00'),row('14:00','19:45')]))).toEqual([]));
  it('rejects a gap that starts before 12:00',()=>
    expect(validation(day([row('09:45','10:00'),row('11:00','19:45')])).length).toBeGreaterThan(0));
  it('rejects two gaps',()=>
    expect(validation(day([row('09:45','12:30'),row('13:00','15:00'),row('15:30','19:45')])).length).toBeGreaterThan(0));
  it('rejects a gap longer than 60 minutes or shorter than 30',()=>{
    expect(validation(day([row('09:45','13:00'),row('14:15','20:00')])).length).toBeGreaterThan(0);
    expect(validation(day([row('09:45','13:00'),row('13:15','19:00')])).length).toBeGreaterThan(0);
  });
  it('rejects a gap that ends after 15:00',()=>
    expect(validation(day([row('09:45','14:30'),row('15:30','19:45')])).length).toBeGreaterThan(0));
  it('counts only the rows toward the total',()=>{
    expect(validation(day([row('09:45','13:00'),row('14:00','19:15')])).length).toBeGreaterThan(0);
  });
  it('accepts a gap of exactly 30 minutes',()=>
    expect(validation(day([row('09:45','13:00'),row('13:30','19:15')]))).toEqual([]));
  it('accepts a gap of exactly 60 minutes',()=>
    expect(validation(day([row('09:45','13:00'),row('14:00','19:45')]))).toEqual([]));
  it('accepts a gap starting at 12:00',()=>
    expect(validation(day([row('09:45','12:00'),row('13:00','19:45')]))).toEqual([]));
  it('accepts a gap ending at 15:00',()=>
    expect(validation(day([row('09:45','14:00'),row('15:00','19:45')]))).toEqual([]));
  it('adjustLongDay uses the work sum and keeps the gap',()=>{
    const plan={date:'2026-12-01',totalHours:'09:30',tasks:[row('09:45','13:00'),row('14:00','20:15')]};
    const out=adjustLongDay(plan);
    expect(out.tasks.at(-1).end).toBe('20:00');
    expect(out.totalHours).toBe('09:15');
    const ok={date:'2026-12-01',totalHours:'09:15',tasks:[row('09:45','13:00'),row('14:00','20:00')]};
    expect(adjustLongDay(ok)).toBe(ok);
  });
  it('adjustLongDay leaves overlapping or out-of-order rows alone',()=>{
    const overlap={date:'2026-12-01',totalHours:'09:45',tasks:[row('09:45','15:00'),row('14:00','19:30')]};
    expect(adjustLongDay(overlap)).toBe(overlap);
  });
});

describe('each row has its own client and module', () => {
  const tickets = [{ticket:'ASPL-170001', client:'Care Aurangabad ', module:'Laboratory'}, {ticket:'ASPL-170002', client:''}];
  it('takes them from the ticket picked for the row', () => {
    const row = {description:'Fixed the lab layout.', client:'Augastam (New Product)', module:'Augastam ai'};
    expect(tagTask(row, 'ASPL-170001', tickets)).toMatchObject({client:'Care Aurangabad', module:'Laboratory', ticket:'ASPL-170001'});
    // A ticket whose client ACE did not list, or no ticket: the row keeps its own.
    expect(tagTask(row, 'ASPL-170002', tickets)).toMatchObject({client:'Augastam (New Product)', module:'Augastam ai'});
    expect(tagTask(row, '', tickets).client).toBe('Augastam (New Product)');
  });
  it('flags an empty or unknown client or module', () => {
    const plan = {date:'2026-12-03', tasks:[{client:'care  aurangabad', module:'Laboratory'}, {client:'', module:'Payroll'}]};
    const lists = {clients:['Care Aurangabad'], modules:['Laboratory']};
    expect(aceFieldIssues([plan], lists)).toEqual(['2026-12-03, row 2: choose the client.',
      '2026-12-03, row 2: "Payroll" is not an ACE module. Pick one from the list.']);
    expect(aceFieldIssues([plan], {})).toEqual(['2026-12-03, row 2: choose the client.']);
  });
  it('are sent with rows that need a ticket', () => {
    const plan = {date:'2026-12-03', tasks:[{description:'Lab work', start:'09:45', end:'11:45', client:'Care Aurangabad', module:'Laboratory'}]};
    expect(ticketlessRows([plan])[0].tasks[0]).toEqual({index:0, description:'Lab work', minutes:120, client:'Care Aurangabad', module:'Laboratory'});
  });
});
describe('ACE ticket guideline hints',()=>{
  it('asks for the root cause and permanent fix on an issue ticket until the remarks give them',()=>{
    const bug={taskType:'Bug', keyword:'Prescription Print Issue', description:'Prescription printout cut the last line.', employeeRemarks:'I changed the print layout.'};
    expect(guidelineHints(bug)).toEqual([expect.stringContaining('root cause (RCA)')]);
    expect(guidelineHints({...bug, employeeRemarks:'I changed the layout. Root cause: a fixed page height. Permanent fix: the page now grows.'})).toEqual([]);
    expect(guidelineHints({...bug, taskType:'New Requirement', description:'I fixed the vitals save error.'})).toHaveLength(1);
    expect(guidelineHints({...bug, employeeRemarks:'I changed it because the doctor asked.'})).toHaveLength(1);
  });
  it('says nothing for new work, and flags a keyword that is a word list',()=>{
    const work={taskType:'New Requirement', keyword:'Triage Alert View', description:'I added the triage alert view.', employeeRemarks:'I added it.'};
    expect(guidelineHints(work)).toEqual([]);
    expect(guidelineHints({...work, keyword:'triage, alert, view'})).toEqual([expect.stringContaining('name of the issue')]);
  });
});

describe('pickOptions', () => {
  const clients = [' Medtrial Interface', 'Augastam (New Product)', 'Care Aurangabad', 'Care Hospital, Nagpur',
    'Yashoda  Medicity', 'Yashoda Medicity'];
  it('offers every client until something is typed, each once', () => {
    expect(pickOptions(clients, null)).toEqual([' Medtrial Interface', 'Augastam (New Product)', 'Care Aurangabad',
      'Care Hospital, Nagpur', 'Yashoda  Medicity']);
    expect(pickOptions(clients, '  ')).toHaveLength(5);
  });
  it('finds a client by any of its words, in any order and case', () => {
    expect(pickOptions(clients, 'care')).toEqual(['Care Aurangabad', 'Care Hospital, Nagpur']);
    expect(pickOptions(clients, 'nagpur CARE')).toEqual(['Care Hospital, Nagpur']);
    expect(pickOptions(clients, 'nobody')).toEqual([]);
  });
  it('is empty while the list has not been read from ACE', () => {
    expect(pickOptions(undefined, 'care')).toEqual([]);
  });
});

describe('firstPick', () => {
  it('is the exact name when there is one, not a longer name listed before it', () => {
    expect(firstPick(['Akhil Billing', 'Billing '], ' billing')).toBe(1);
  });
  it('is the first match otherwise, and nothing while the box is empty', () => {
    expect(firstPick(['Care Aurangabad', 'Care Hospital'], 'care')).toBe(0);
    expect(firstPick(['Care Aurangabad'], ' ')).toBe(-1);
    expect(firstPick([], 'x')).toBe(-1);
  });
});
