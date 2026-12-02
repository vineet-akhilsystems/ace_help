import {describe, expect, it, test} from 'vitest';
import {agentPayload, mergeIncomingDraft, newDrafts, reviewFromSearch, reviewAction, daysInUse} from './agent';

const base = {date:'2026-10-26', toDate:'2026-10-28', notes:'met Yash', perDay:{'2026-10-27':'demo'}, agent:'claude'};

describe('agentPayload', () => {
  test('single day sends shared notes and no end date', () => {
    expect(agentPayload({...base, range:false, perDayMode:false}))
      .toEqual({fromDate:'2026-10-26', toDate:null, agent:'claude', notes:'met Yash', perDay:{}});
  });
  test('per-day range sends per-day notes only', () => {
    expect(agentPayload({...base, range:true, perDayMode:true}))
      .toEqual({fromDate:'2026-10-26', toDate:'2026-10-28', agent:'claude', notes:'', perDay:{'2026-10-27':'demo'}});
  });
});

describe('newDrafts', () => {
  test('ignores drafts already seen', () => {
    const list = [{date:'2026-10-26', createdAt:'2026-10-27T10:00:00Z', tasks:3},
                  {date:'2026-10-24', createdAt:'2026-10-27T09:00:00Z', tasks:2}];
    expect(newDrafts(list, {'2026-10-24':'2026-10-27T09:00:00Z'}).map(d => d.date)).toEqual(['2026-10-26']);
  });
});

describe('mergeIncomingDraft', () => {
  const plan = {date:'2026-10-26', tasks:[{description:'mine'}]};
  const draft = {date:'2026-10-26', tasks:[{description:'agent'}]};
  test('mergeIncomingDraft keeps edited plan', () => {
    const plans = [plan];
    const result = mergeIncomingDraft(plans, draft, true);
    expect(result.plans).toBe(plans);
    expect(result.notice).toBe('A new draft from your agent for 2026-10-26 is ready. Load it?');
  });
  test('mergeIncomingDraft replaces unedited plan', () => {
    expect(mergeIncomingDraft([plan], draft, false)).toEqual({plans:[draft], notice:null});
  });
  test('mergeIncomingDraft appends a new date in date order', () => {
    const other = {date:'2026-10-24', tasks:[]};
    expect(mergeIncomingDraft([plan], other, true).plans.map(p => p.date)).toEqual(['2026-10-24', '2026-10-26']);
  });
});

test('single-day run keeps typed notes even if per-day mode was left on', () => {
  expect(agentPayload({...base, range:false, perDayMode:true}).notes).toBe('met Yash');
});

describe('reviewFromSearch', () => {
  test('reads a date', () => expect(reviewFromSearch('?review=2026-12-01')).toBe('2026-12-01'));
  test('ignores anything else', () => {
    expect(reviewFromSearch('?review=x')).toBeNull();
    expect(reviewFromSearch('')).toBeNull();
  });
});

describe('reviewAction', () => {
  test('loads when nothing is in the way', () => {
    expect(reviewAction({edited:{}, busy:false})).toBe('load');
    expect(reviewAction({edited:{'2026-12-01':false}, busy:false})).toBe('load');
  });
  test('offers when any day in view has edits, not only the review day', () => {
    expect(reviewAction({edited:{'2026-12-01':true}, busy:false})).toBe('offer');
    expect(reviewAction({edited:{'2026-11-30':true, '2026-12-01':false}, busy:false})).toBe('offer');
  });
  test('offers while a fill or draft is running', () => {
    expect(reviewAction({edited:{}, busy:true})).toBe('offer');
  });
});

describe('daysInUse', () => {
  const plans = [{date: '2026-12-01'}, {date: '2026-11-30'}];
  it('reports nothing for a plan that is only loaded, such as the morning review', () => {
    expect(daysInUse({plans, edited: {}, viewDays: ['2026-12-01']})).toEqual([]);
    expect(daysInUse({plans, edited: {'2026-12-01': false}})).toEqual([]);
  });
  it('reports the days whose rows or descriptions were edited', () => {
    expect(daysInUse({plans, edited: {'2026-12-01': true}})).toEqual(['2026-12-01']);
  });
  it('reports every planned day while a fill runs or waits to be resumed', () => {
    expect(daysInUse({plans, filling: true})).toEqual(['2026-11-30', '2026-12-01']);
  });
  it('reports the days in view while a recording or a draft run is going, even with no plan yet', () => {
    expect(daysInUse({plans: [], recording: true, viewDays: ['2026-12-01']})).toEqual(['2026-12-01']);
    expect(daysInUse({plans: [], drafting: true, viewDays: ['2026-11-28', '2026-11-30']})).toEqual(['2026-11-28', '2026-11-30']);
  });
  it('drops days already saved in ACE, so a day the user filled is not reported as still open', () => {
    const results = {days: [{date: '2026-12-01', status: 'saved'}, {date: '2026-11-30', status: 'filled'}]};
    expect(daysInUse({plans, edited: {'2026-12-01': true, '2026-11-30': true}, filling: true, results}))
      .toEqual(['2026-11-30']);
    expect(daysInUse({plans, filling: true, results, savedDays: {'2026-11-30': {status: 'filled'}}}))
      .toEqual([]);  // saved by the user in ACE after the fill
    expect(daysInUse({plans, filling: true, results: {days: [{date: '2026-12-01', status: 'skipped'}]}}))
      .toEqual(['2026-11-30']);
  });
  it('lists each day once', () => {
    expect(daysInUse({plans, edited: {'2026-12-01': true}, filling: true, recording: true, viewDays: ['2026-12-01']}))
      .toEqual(['2026-11-30', '2026-12-01']);
  });
});
