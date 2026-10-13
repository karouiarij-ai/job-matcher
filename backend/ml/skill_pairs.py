"""Hand-written skill pairs to calibrate the skill-matching threshold.

EQUIVALENT pairs name the same skill: spelling variants, abbreviations,
synonyms and French/English translations. A recruiter would accept either
one for the other.

DIFFERENT pairs are related but distinct skills (same field, often similar
words): a recruiter would not accept one for the other. They are the hard
cases; unrelated pairs (Java / nursing) are trivially separated and would
make the threshold look better than it is.

The pairs cover the sectors of the catalogue (IT, finance, sales, customer
service, health, HR, industry, marketing). They were written from general
domain knowledge, without looking at the labeled test set, so the threshold
chosen on them is independent of the evaluation.
"""

EQUIVALENT = [
    # IT
    ("Spring Boot", "SpringBoot"),
    ("JavaScript", "JS"),
    ("Node.js", "NodeJS"),
    ("React", "React.js"),
    ("PostgreSQL", "Postgres"),
    ("Git", "GitHub / Git"),
    ("REST APIs", "API REST"),
    ("Machine Learning", "apprentissage automatique"),
    ("Microsoft Excel", "Excel"),
    ("MS Office", "Microsoft Office"),
    ("Développement web", "web development"),
    ("Base de données", "databases"),
    ("Réseaux informatiques", "computer networking"),
    ("Tests unitaires", "unit testing"),
    # Finance and accounting
    ("Comptabilité", "accounting"),
    ("comptabilité générale", "general accounting"),
    ("Fiscalité", "taxation"),
    ("Contrôle de gestion", "management control"),
    ("Paie", "payroll"),
    ("Rapprochement bancaire", "bank reconciliation"),
    ("Analyse financière", "financial analysis"),
    # Sales and customer service
    ("Service client", "customer service"),
    ("Relation client", "customer relationship"),
    ("Négociation commerciale", "sales negotiation"),
    ("Prospection", "prospecting"),
    ("Techniques de vente", "sales techniques"),
    ("Gestion des réclamations", "complaint handling"),
    ("Télévente", "telesales"),
    # Health
    ("Soins infirmiers", "nursing care"),
    ("Hygiène hospitalière", "hospital hygiene"),
    # HR and administration
    ("Recrutement", "recruitment"),
    ("Gestion administrative", "administrative management"),
    ("Ressources humaines", "human resources"),
    # Industry and quality
    ("Maintenance industrielle", "industrial maintenance"),
    ("ISO 9001", "norme ISO 9001"),
    ("Gestion de la qualité", "quality management"),
    # Marketing and soft skills
    ("Marketing digital", "digital marketing"),
    ("Réseaux sociaux", "social media"),
    ("Gestion de projet", "project management"),
    ("Travail en équipe", "teamwork"),
    ("Anglais", "English"),
    ("Français courant", "fluent French"),
]

DIFFERENT = [
    # IT
    ("Java", "JavaScript"),
    ("React", "Angular"),
    ("Python", "Java"),
    ("SQL", "NoSQL"),
    ("Frontend development", "backend development"),
    ("Docker", "Kubernetes"),
    ("Windows Server", "Linux administration"),
    ("Tests unitaires", "tests de charge"),
    ("Excel", "Word"),
    ("Développement mobile", "développement web"),
    ("Cybersécurité", "administration réseau"),
    ("Data engineering", "data visualization"),
    # Finance and accounting
    ("Comptabilité", "audit"),
    ("Fiscalité", "paie"),
    ("Comptabilité générale", "comptabilité analytique"),
    ("Contrôle de gestion", "trésorerie"),
    ("Recouvrement", "facturation"),
    ("Sage Comptabilité", "SAP"),
    # Sales and customer service
    ("Vente", "achat"),
    ("Prospection", "fidélisation client"),
    ("Service client", "service après-vente technique"),
    ("Télévente", "vente en magasin"),
    ("Gestion des stocks", "merchandising"),
    ("Négociation commerciale", "gestion des litiges"),
    # Health
    ("Soins infirmiers", "pharmacie"),
    ("Aide-soignant", "kinésithérapie"),
    ("Analyses de laboratoire", "imagerie médicale"),
    # HR and administration
    ("Recrutement", "formation"),
    ("Gestion de la paie", "gestion des carrières"),
    ("Secrétariat", "comptabilité"),
    # Industry and quality
    ("Maintenance électrique", "maintenance mécanique"),
    ("Gestion de la qualité", "gestion de production"),
    ("HSE", "contrôle qualité"),
    ("Soudure", "usinage"),
    ("Automatisme", "électronique"),
    # Marketing and soft skills
    ("Marketing digital", "communication interne"),
    ("SEO", "SEA"),
    ("Community management", "graphic design"),
    ("Gestion de projet", "gestion d'équipe"),
    ("Anglais", "Allemand"),
    ("Français", "Arabe"),
    ("Leadership", "autonomie"),
]
