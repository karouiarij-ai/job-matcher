# Guide d'annotation : qualité du parsing des CV

Version 1

## Objectif

Pour chaque CV, l'outil affiche à gauche le texte du CV (nom et coordonnées masqués) et à droite ce que le parseur en a extrait. Vous corrigez cette extraction. Vos corrections servent de référence pour mesurer la précision et le rappel du parseur, champ par champ.

Jugez **par rapport au texte affiché à gauche** : c'est exactement ce que le parseur a reçu. Les sections « Centres d'intérêt » et « Contact » ne lui sont pas envoyées et ne sont pas affichées ; une compétence qui n'apparaît que là ne compte pas comme oubliée.

## Champs à corriger

Les **compétences** et les **années d'expérience** sont obligatoires pour chaque CV. Les expériences, diplômes et langues sont facultatifs : corrigez-les si vous avez le temps, et ne cochez « Terminé » que sur les champs vraiment relus. Un champ non terminé n'est pas compté.

## Juger un élément extrait

Chaque élément extrait reçoit un verdict :

| Verdict | Sens | Exemples (compétences) |
|---|---|---|
| **Correct** | Présent dans le CV et c'est bien une compétence | « Excel », « Comptabilité générale », « Spring Boot », « Gestion de stock » |
| **Bruit** | Présent dans le CV, mais ce n'est pas une compétence | trait de personnalité (« Dynamique », « Rigoureux »), langue parlée, diplôme, intitulé de poste, nom d'entreprise, titre de rubrique (« Backend », « Outils ») |
| **Absent** | Le CV ne permet pas de l'affirmer : inventé ou mal lu | « Python » alors que le CV n'en parle jamais |
| **Doublon** | Même compétence qu'un autre élément déjà jugé correct | « SpringBoot » à côté de « Spring Boot », « MS Excel » à côté de « Excel » |

Règles pour les compétences :

- **Une compétence** est un outil, une technologie, un langage de programmation, un logiciel, une méthode, une certification ou un savoir-faire métier (« Recouvrement », « Soins infirmiers », « Négociation commerciale »). C'est la définition donnée au parseur.
- Les **compétences comportementales** (« Communication », « Travail en équipe », « Gestion du temps ») sont **correctes** si le CV les cite comme compétences. Les **adjectifs** qui décrivent la personne (« Motivé », « Sérieux ») sont du **bruit**.
- Une compétence **déduite** de l'expérience est correcte si le texte l'affirme clairement : « tenue de la comptabilité de 30 clients » justifie « Comptabilité ». Une déduction lointaine est **absente**.
- Une compétence **reformulée** ou traduite reste correcte (« Gestion de projet » pour « Project management »).
- Pour un **doublon**, gardez « Correct » sur la forme la plus complète et marquez l'autre « Doublon ».
- En cas d'hésitation entre correct et bruit, demandez-vous : un recruteur l'écrirait-il dans une liste de compétences recherchées ? Notez le cas dans la note du CV.

Pour les autres champs :

- **Expériences** : un élément par poste, stage ou mission, intitulé et entreprise. Correct si le poste existe dans le CV, même si l'entreprise manque ; absent si le poste n'existe pas ou si l'intitulé est faux ; doublon si le même poste apparaît deux fois.
- **Diplômes** : un élément par diplôme ou formation diplômante. Une certification courte (MOOC, attestation) est du bruit.
- **Langues** : langues parlées seulement, sans le niveau.

## Ajouter ce qui manque

Sous les éléments extraits, ajoutez chaque élément **oublié** par le parseur (une compétence par ligne, puis Entrée). Ne rajoutez pas une compétence déjà extraite sous une autre forme : si « Excel » est extrait, n'ajoutez pas « Microsoft Excel ».

Pour les compétences, ajoutez ce qu'un lecteur attentif retiendrait comme compétence : tout ce qui figure dans la rubrique Compétences, et les outils ou savoir-faire clairement nommés dans les expériences et projets. Ne recopiez pas chaque mot d'une phrase.

Quand tous les éléments ont un verdict et que plus rien ne manque, cliquez sur **Terminé** pour ce champ.

## Années d'expérience

Le parseur calcule le total à partir des dates de la rubrique Expérience. L'outil affiche sa valeur et les périodes qu'il a trouvées, déjà fusionnées (les périodes qui se chevauchent ne comptent qu'une fois).

1. Relisez les dates de chaque poste dans le texte du CV.
2. Calculez le total en mois, avec les conventions suivantes (ce sont celles du système ; elles rendent la valeur de référence non ambiguë) :
   - les mois de début et de fin comptent tous les deux : « janv. 2022 – mars 2022 » = 3 mois ;
   - les chevauchements ne comptent qu'une fois ;
   - un poste en cours (« présent », « aujourd'hui ») compte jusqu'au mois actuel, et une date de fin future s'arrête au mois actuel ;
   - une année sans mois compte de janvier (début) à décembre (fin) : « 2018 – 2021 » = 48 mois ;
   - stages et missions comptent ; les formations non ;
   - un poste avec une seule date (« août 2021 », sans fin ni durée) ne compte pas : sa durée est inconnue. Si un poste a une durée écrite (« 6 mois ») sans dates, comptez-la et signalez-le dans la note.
3. Écrivez le total en années, avec une décimale (44 mois → 3,7).
4. Si le CV ne donne aucune date d'expérience, cochez **Inconnue**.

Une valeur du parseur est jugée correcte si elle est à moins de 6 mois de la vôtre. Écrivez donc votre propre calcul, même si celui du parseur vous semble proche.

## Conseils pratiques

- Vos réponses sont enregistrées dans le navigateur à chaque clic. Cliquez sur **Exporter** à la fin (et de temps en temps) et gardez le fichier.
- Le bouton « Tout le reste correct » met « Correct » sur les éléments sans verdict : utilisez-le seulement après avoir lu la liste entière.
- Comptez environ 5 à 8 minutes par CV.
