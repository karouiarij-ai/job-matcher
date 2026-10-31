import { RecommendationOut } from '../../core/api/models';

const skill = (s: string) => ({ skill: s, via: 'list' as const, cv_skill: s });

/** An ISO date `days` before `today`. */
function daysAgo(today: Date, days: number): string {
  const d = new Date(today);
  d.setDate(d.getDate() - days);
  return d.toISOString().slice(0, 10);
}

/**
 * The example card of the home page: an invented offer and an invented
 * profile, drawn by the real match card so the home page shows exactly what
 * a candidate gets. It is labelled "Example" where it is shown.
 */
export function sampleMatch(today: Date): RecommendationOut {
  return {
    offer_id: 0,
    title: 'Analyste financier (H/F)',
    company: 'Exemple SA',
    city: 'Tunis',
    contract_type: 'CDI',
    language: 'fr',
    url: null,
    score: 0.81,
    base_score: 0.81,
    breakdown: [
      // The hand-set weights of the chosen configuration (ml/late_fusion.py, DEFAULT_WEIGHTS).
      { field: 'skills', similarity: 0.84, weight: 0.5, contribution: 0.42 },
      { field: 'description', similarity: 0.78, weight: 0.3, contribution: 0.234 },
      { field: 'title', similarity: 0.78, weight: 0.2, contribution: 0.156 },
    ],
    skills: {
      coverage: 0.71,
      matched: ['Excel', 'Analyse financière', 'Reporting', 'Contrôle de gestion', 'SAP'].map(skill),
      missing: ['Power BI', 'IFRS'].map(skill),
      matched_nice: [skill('Anglais')],
      missing_nice: [skill('VBA')],
    },
    requirements: {
      experience: { min_years: 2, max_years: 5, candidate_years: 3, fit: 1, penalty: 0 },
      education: { required_level: 'bac+5', candidate_level: 'bac+5', fit: 1, penalty: 0 },
    },
    details: {
      sector: 'Banque / Finance',
      work_mode: 'Hybride',
      salary: '2200 - 2800 TND / Mois',
      published_at: daysAgo(today, 1),
      closes_at: null,
      languages: [],
      description: null,
    },
  };
}
