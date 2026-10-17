import { TestBed } from '@angular/core/testing';

import { MonthPicker } from './month-picker';
import { Periods } from './periods';
import { PeriodRow, currentMonth } from './profile-form';

describe('Month picker', () => {
  function picker(inputs: Record<string, unknown>) {
    const fixture = TestBed.createComponent(MonthPicker);
    fixture.componentRef.setInput('label', 'To');
    for (const [k, v] of Object.entries(inputs)) fixture.componentRef.setInput(k, v);
    fixture.detectChanges();
    const el = fixture.nativeElement as HTMLElement;
    const month = (name: string) => el.querySelector<HTMLButtonElement>(`[aria-label="${name}"]`)!;
    return { fixture, el, month };
  }

  it('opens on the value year and marks the picked month', () => {
    const { el, month } = picker({ value: '2021-03' });
    expect(el.querySelector('.year')?.textContent).toBe('2021');
    expect(month('Mar 2021').getAttribute('aria-pressed')).toBe('true');
    expect(el.querySelector('.value')?.textContent).toBe('Mar 2021');
  });

  it('disables months before the start and after the current month', () => {
    const { month } = picker({ value: null, min: '2021-05', max: '2021-10' });
    expect(month('Apr 2021').disabled).toBe(true);
    expect(month('May 2021').disabled).toBe(false);
    expect(month('Nov 2021').disabled).toBe(true);
  });

  it('tints the period being built', () => {
    const { month } = picker({ value: '2021-06', rangeStart: '2021-03', rangeEnd: '2021-06' });
    expect(month('Feb 2021').classList).not.toContain('is-in');
    expect(month('Apr 2021').classList).toContain('is-in');
  });

  it('emits the picked month', () => {
    const { fixture, month } = picker({ value: '2021-03' });
    const got: string[] = [];
    fixture.componentInstance.picked.subscribe((v) => got.push(v));
    month('Jul 2021').click();
    expect(got).toEqual(['2021-07']);
  });

  it('moves with the arrows and crosses into the next year', () => {
    const { fixture, el } = picker({ value: '2020-12', max: '2022-12' });
    el.querySelector('.grid')!.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
    fixture.detectChanges();
    expect(el.querySelector('.year')?.textContent).toBe('2021');
    expect(el.querySelector('[aria-label="Jan 2021"]')?.getAttribute('tabindex')).toBe('0');
  });
});

describe('Periods editor', () => {
  const rows = (): PeriodRow[] => [
    { start: '2020-01', end: '2020-12', key: 1 },
    { start: '2020-07', end: '2021-06', key: 2 },
  ];

  function editor(periods = rows()) {
    const fixture = TestBed.createComponent(Periods);
    fixture.componentRef.setInput('periods', periods);
    fixture.detectChanges();
    return { fixture, page: fixture.componentInstance as any, el: fixture.nativeElement as HTMLElement };
  }

  it('draws one bar per period and explains the merge', () => {
    const { el } = editor();
    expect(el.querySelectorAll('.bar')).toHaveLength(2);
    expect(el.querySelectorAll('.counted')).toHaveLength(1);       // the two overlap: one counted range
    expect(el.querySelector('figcaption')?.textContent).toContain('1 year 6 months');
    expect(el.querySelector('figcaption')?.textContent).toContain('6 months overlap and count once');
  });

  it('adds a period and asks for the start before the end', () => {
    const { fixture, page, el } = editor();
    page.add();
    fixture.detectChanges();
    expect(el.querySelectorAll('km-month-picker')).toHaveLength(1);
    expect(el.querySelector('.present--wait')?.textContent).toContain('start month first');

    const row = page.periods().at(-1);
    page.setStart(row, '2022-02');
    fixture.detectChanges();
    expect(el.querySelectorAll('km-month-picker')).toHaveLength(2);
  });

  it('clears an end that a later start made impossible', () => {
    const { page } = editor();
    page.setStart(page.periods()[0], '2021-03');
    expect(page.periods()[0]).toMatchObject({ start: '2021-03', end: '' });
  });

  it('switches between an end month and "I still work here"', () => {
    const { page } = editor();
    page.setCurrent(page.periods()[0], true);
    expect(page.periods()[0].end).toBeNull();
    page.setCurrent(page.periods()[0], false);
    expect(page.periods()[0].end).toBe('');
    expect(currentMonth()).toMatch(/^\d{4}-\d{2}$/);
  });
});
