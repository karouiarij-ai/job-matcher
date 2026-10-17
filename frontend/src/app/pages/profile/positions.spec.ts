import { TestBed } from '@angular/core/testing';

import { MonthPicker } from './month-picker';
import { Positions } from './positions';
import { ExperienceRow } from './profile-form';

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

describe('Positions editor', () => {
  const jobs = (): ExperienceRow[] => [
    { title: 'Data analyst', company: 'Vermeg', start: '2020-01', end: '2020-12', key: 1 },
    { title: 'BI intern', company: 'Sofrecom', start: '2020-07', end: '2021-06', key: 2 },
    { title: 'Freelance', company: null, start: '', end: '', key: 3 },
  ];

  function editor(positions = jobs()) {
    const fixture = TestBed.createComponent(Positions);
    fixture.componentRef.setInput('positions', positions);
    fixture.detectChanges();
    return { fixture, page: fixture.componentInstance as any, el: fixture.nativeElement as HTMLElement };
  }

  it('draws one labelled bar per dated position and explains the merge', () => {
    const { el } = editor();
    expect(el.querySelectorAll('.bar')).toHaveLength(2);                 // Freelance has no dates
    expect([...el.querySelectorAll('.lane-label')].map((l) => l.textContent?.trim()))
      .toEqual(['Data analyst', 'BI intern', 'Counted']);
    expect(el.querySelectorAll('.counted')).toHaveLength(1);            // the two overlap: one range
    expect(el.querySelector('figcaption')?.textContent).toContain('1 year 6 months');
    expect(el.querySelector('figcaption')?.textContent).toContain('6 months overlap and count once');
  });

  it('shows each position with its dates, and offers dates to one without', () => {
    const { el } = editor();
    const rows = el.querySelectorAll('.pos');
    expect(rows[0].querySelector('.dates__text')?.textContent).toBe('Jan 2020 – Dec 2020');
    expect(rows[0].querySelector('.dates__len')?.textContent).toBe('1 year');
    expect(rows[2].querySelector('.dates--none')?.textContent).toContain('Add dates');
  });

  it('adds a position with its dates open, asking for the start before the end', () => {
    const { fixture, page, el } = editor();
    page.add();
    fixture.detectChanges();
    const last = el.querySelectorAll('.pos')[3];
    expect(last.querySelectorAll('km-month-picker')).toHaveLength(1);
    expect(last.querySelector('.present--wait')?.textContent).toContain('start month first');

    page.setStart(page.positions().at(-1), '2022-02');
    fixture.detectChanges();
    expect(el.querySelectorAll('.pos')[3].querySelectorAll('km-month-picker')).toHaveLength(2);
  });

  it('clears an end that a later start made impossible', () => {
    const { page } = editor();
    page.setStart(page.positions()[0], '2021-03');
    expect(page.positions()[0]).toMatchObject({ start: '2021-03', end: '' });
  });

  it('switches between an end month and "I still work here", and removes dates', () => {
    const { page } = editor();
    page.setCurrent(page.positions()[0], true);
    expect(page.positions()[0].end).toBeNull();
    page.setCurrent(page.positions()[0], false);
    expect(page.positions()[0].end).toBe('');
    page.clearDates(page.positions()[0]);
    expect(page.positions()[0]).toMatchObject({ start: '', end: '' });
  });

  it('names untitled dates found in the CV', () => {
    const { el } = editor([{ title: '', company: null, start: '2019-01', end: '2019-06', key: 9 }]);
    expect(el.querySelector('.lane-label')?.textContent?.trim()).toBe('Untitled position');
    expect(el.querySelector('input')?.getAttribute('placeholder')).toBe('Which job were these dates for?');
  });
});
