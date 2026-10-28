import { TestBed } from '@angular/core/testing';

import { RecommendationOut } from '../../core/api/models';
import { MatchCard } from './match-card';
import { MatchWhy } from './match-why';
import { PanelSection } from './offer-panel';

const skill = (s: string) => ({ skill: s, via: 'list' as const, cv_skill: s });

function rec(over: Partial<RecommendationOut> = {}): RecommendationOut {
  return {
    offer_id: 7, title: 'Développeur Java', company: 'Acme', city: 'Tunis', contract_type: 'CDI', language: 'fr',
    url: 'https://www.keejob.com/offres-emploi/7/', score: 0.7, base_score: 0.74,
    breakdown: [
      { field: 'skills', similarity: 0.8, weight: 0.3, contribution: 0.24 },
      { field: 'description', similarity: 0.7, weight: 0.5, contribution: 0.35 },
      { field: 'title', similarity: 0.75, weight: 0.2, contribution: 0.15 },
    ],
    skills: {
      coverage: 0.5,
      matched: ['Java', 'Spring Boot', 'SQL'].map(skill),
      missing: ['Kubernetes', 'Kafka', 'Jenkins'].map(skill),
      matched_nice: [], missing_nice: [skill('Go')],
    },
    requirements: {
      experience: { min_years: 5, max_years: null, candidate_years: 3.2, fit: 0.6, penalty: 0.04 },
      education: { required_level: 'bac+5', candidate_level: 'bac+5', fit: 1, penalty: 0 },
    },
    details: null,
    ...over,
  } as RecommendationOut;
}

describe('Match card', () => {
  function render(r: RecommendationOut) {
    TestBed.configureTestingModule({ imports: [MatchCard] });
    const fixture = TestBed.createComponent(MatchCard);
    fixture.componentRef.setInput('rec', r);
    fixture.componentRef.setInput('rank', 2);
    fixture.detectChanges();
    return { fixture, el: fixture.nativeElement as HTMLElement };
  }

  it('summarizes the skills: the coverage and the first chips of each kind', () => {
    const { el } = render(rec());
    expect(el.textContent).toContain('You have 3 of the 6 required skills');
    const have = [...el.querySelectorAll('.row--match .chip')].map((c) => c.textContent!.replace('check', '').trim());
    expect(have).toEqual(['Java', 'Spring Boot', 'SQL']);
    const lack = [...el.querySelectorAll('.row--missing .chip')].map((c) => c.textContent!.replace(', nice to have', '').trim());
    expect(lack).toEqual(['Kubernetes', 'Kafka', 'Jenkins', 'Go']);
    expect(el.querySelector('.row--missing .chip--nice')!.textContent).toContain('Go');
  });

  it('lists the unmet requirement first', () => {
    const { el } = render(rec());
    const flags = [...el.querySelectorAll('.flag')];
    expect(flags.map((f) => f.querySelector('.flag__kind')!.textContent)).toEqual(['Experience', 'Education']);
    expect(flags[0].classList.contains('flag--meets')).toBe(false);
    expect(flags[1].classList.contains('flag--meets')).toBe(true);
    expect(flags[0].textContent).toContain('Asks for at least 5 years. You have 3.2.');
  });

  it('shows the score by part with the points the requirements removed', () => {
    const { el } = render(rec());
    expect(el.querySelectorAll('.bar:not(.bar--minus)').length).toBe(3);
    expect(el.querySelector('.bar--minus .bar__value')!.textContent).toBe('−4');
  });

  it('keeps the full explanation out of the card', () => {
    const { el } = render(rec());
    expect(el.querySelector('km-match-why')).toBeNull();
    expect(el.querySelector('.more')).toBeNull();
  });

  it('opens the panel at the explanation or at the offer', () => {
    const { fixture, el } = render(rec({ details: { sector: null, work_mode: null, salary: null, published_at: null,
      closes_at: null, languages: [], description: 'x' } }));
    const asked: PanelSection[] = [];
    fixture.componentInstance.moreDetails.subscribe((s) => asked.push(s));
    (el.querySelector('.why') as HTMLButtonElement).click();
    (el.querySelector('.details-btn') as HTMLButtonElement).click();
    expect(asked).toEqual(['why', 'offer']);
  });

  it('says so when the offer lists no skills', () => {
    const { el } = render(rec({ skills: { coverage: 0, matched: [], missing: [], matched_nice: [], missing_nice: [] } }));
    expect(el.textContent).toContain('The offer lists no specific skills.');
    expect(el.querySelector('.cover')).toBeNull();
  });
});

describe('Full explanation', () => {
  it('shows every skill behind "+N more", the requirements and the breakdown', () => {
    TestBed.configureTestingModule({ imports: [MatchWhy] });
    const fixture = TestBed.createComponent(MatchWhy);
    const many = Array.from({ length: 11 }, (_, i) => skill(`S${i}`));
    fixture.componentRef.setInput('rec', rec({ skills: { coverage: 1, matched: many, missing: [], matched_nice: [], missing_nice: [] } }));
    fixture.detectChanges();
    const el = fixture.nativeElement as HTMLElement;
    expect(el.querySelectorAll('.chip--match').length).toBe(8);
    (el.querySelector('.more') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(el.querySelectorAll('.chip--match').length).toBe(11);
    expect(el.textContent).toContain('Requirements');
    expect(el.textContent).toContain('How the score is made');
    expect(el.querySelector('.total')!.textContent).toContain('70');
  });
});
