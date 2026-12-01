# Contrat de données SenMarket (v1.0)

Ce document décrit exactement ce que contiennent les 8 tables : colonnes, types, clés, relations, unités.
Tous les modules (génération, nettoyage, analyse, puis bases de données, Spark, dbt) s'appuient dessus.
Les données sont **synthétiques** : elles ne représentent ni des transactions réelles ni des statistiques officielles.

## 1. Trois décisions, écrites avant de générer

1. **Granularité.** Une ligne de `commandes` est une commande ; une ligne de `lignes_commande` est un produit dans une commande. Le « panier » d'une commande est la somme de ses lignes, jamais la valeur d'une seule ligne.
2. **Identifiants.** Chaque entité a un identifiant texte stable avec préfixe (section 2). Un nom n'est jamais une clé : deux clients homonymes seraient sinon fusionnés.
3. **Prix.** Le prix de catalogue est dans `produits.prix_catalogue_xof`. Le **prix payé** est dans `lignes_commande.prix_unitaire_xof` : il peut différer du catalogue (promotion jusqu'à ±10 %). Le catalogue peut ainsi changer sans réécrire l'historique.

> Réponse à la question « quelle table contient le prix payé ? » : `lignes_commande`, colonne `prix_unitaire_xof` (et `montant_xof` pour la ligne entière).

## 2. Identifiants

| Table | Colonne | Format | Exemple |
|---|---|---|---|
| clients | `client_id` | `CLI` + 7 chiffres | `CLI0000001` |
| vendeurs | `vendeur_id` | `VEN` + 7 chiffres | `VEN0000001` |
| produits | `produit_id` | `PRD` + 7 chiffres | `PRD0000007` |
| commandes | `commande_id` | `CMD` + 7 chiffres | `CMD0000001` |
| lignes_commande | `ligne_commande_id` | `LIG` + 7 chiffres | `LIG0000001` |
| paiements | `paiement_id` | `PAI` + 7 chiffres | `PAI0000001` |
| avis | `avis_id` | `AVI` + 7 chiffres | `AVI0000001` |
| navigation | `evenement_id` | `NAV` + 7 chiffres | `NAV0000001` |
| navigation | `session_id` | `SES` + 7 chiffres (choix de ce dépôt, le sujet ne fixe pas de préfixe) | `SES0000001` |

Les numéros sont attribués dans l'ordre de génération, donc stables pour une même graine et une même date.

## 3. Les 8 tables

Convention : **PK** clé primaire, **FK** clé étrangère, **obligatoire** = jamais vide dans `processed`.

### clients
| Colonne | Type | Règle |
|---|---|---|
| `client_id` | texte | PK, `CLI`+7 chiffres |
| `nom_client` | texte | obligatoire ; prénom et nom sénégalais avec accents (UTF-8) ; « Inconnu » si manquant |
| `email` | texte | **facultatif** ; synthétique ; laissé vide si manquant |
| `telephone` | texte | **facultatif** ; synthétique, format `+221 7x xxx xx xx` |
| `ville` | texte | obligatoire ; « Inconnue » si manquante |
| `region` | texte | obligatoire ; cohérente avec la ville ; « Inconnue » si la ville l'est |
| `date_inscription` | date | obligatoire ; jamais postérieure à la date d'exécution |

### vendeurs
| Colonne | Type | Règle |
|---|---|---|
| `vendeur_id` | texte | PK |
| `nom_vendeur`, `ville`, `region` | texte | obligatoires (20 vendeurs) |

### produits
| Colonne | Type | Règle |
|---|---|---|
| `produit_id` | texte | PK |
| `nom_produit` | texte | obligatoire |
| `categorie` | texte | 6 à 8 catégories (téléphonie, tissus et mode, alimentation, maison, électroménager, beauté…) |
| `vendeur_id` | texte | FK → vendeurs |
| `prix_catalogue_xof` | entier | de 1 000 à 500 000 ; rejet si ≤ 0 ou > 1 000 000 |
| `actif` | booléen | produit encore vendu ou non |

### commandes
| Colonne | Type | Règle |
|---|---|---|
| `commande_id` | texte | PK |
| `client_id` | texte | FK → clients |
| `date_commande` | date | ≥ `date_inscription` du client ; ≤ `--run-date` ; dans la fenêtre `--jours` (défaut 365) |
| `statut` | texte | `livree`, `expediee`, `en_cours`, `annulee` |

### lignes_commande
| Colonne | Type | Règle |
|---|---|---|
| `ligne_commande_id` | texte | PK |
| `commande_id` | texte | FK → commandes |
| `produit_id` | texte | FK → produits |
| `quantite` | entier | > 0 ; surtout 1 ou 2, maximum 5 |
| `prix_unitaire_xof` | entier | prix payé ; catalogue ±10 % ; rejet si ≤ 0 ou > 1 000 000 |
| `montant_xof` | entier | **= `quantite` × `prix_unitaire_xof`** ; recalculé s'il est manquant ou écrit en texte |

### paiements
| Colonne | Type | Règle |
|---|---|---|
| `paiement_id` | texte | PK |
| `commande_id` | texte | FK → commandes |
| `methode_paiement` | texte | `wave` (~45 %), `orange_money` (~35 %), `carte` (~8 %), `especes` (~12 %) |
| `statut_paiement` | texte | `reussi` (~90 %), `echoue` (~6 %), `en_attente` (~4 %) |
| `montant_xof` | entier | ≥ 0 ; **peut différer** de la somme des lignes (frais, remise, ~1 % des cas) |
| `date_paiement` | date | ≥ `date_commande` |

### avis
| Colonne | Type | Règle |
|---|---|---|
| `avis_id` | texte | PK |
| `client_id` | texte | FK → clients ; **= client de la commande** |
| `produit_id` | texte | FK → produits ; **présent dans la commande** |
| `commande_id` | texte | FK → commandes ; commande `livree` (~10 % d'entre elles ont un avis) |
| `note` | entier | de 1 à 5 |
| `date_avis` | date | ≥ `date_commande` |

### navigation
| Colonne | Type | Règle |
|---|---|---|
| `evenement_id` | texte | PK |
| `session_id` | texte | obligatoire ; une session = plusieurs événements |
| `client_id` | texte | FK → clients, **facultatif** (~30 % de sessions anonymes) |
| `produit_id` | texte | FK → produits, **facultatif** |
| `type_evenement` | texte | `vue_produit` → `ajout_panier` → `debut_paiement` (dans cet ordre dans une session) |
| `date_evenement` | horodatage | jamais postérieur à `--run-date` |

Colonnes **interdites** à ce stade : `stock`, `commentaire`, `reference_transaction` (le Module 1 les crée).

## 4. Relations

```
vendeurs ─< produits ─< lignes_commande >─ commandes >─ clients
                │                              │            │
                ├─< avis >─────────────────────┤            ├─< avis
                │                              ├─< paiements
                └─< navigation >───────────────┴────────────┘ (client_id, produit_id facultatifs)
```

Une clé étrangère n'est valide que si la ligne parente a été **acceptée** : un rejet se propage vers les tables filles (ordre : clients, vendeurs → produits → commandes → lignes_commande, paiements, avis → navigation).

## 5. Unité monétaire

Tous les montants sont en **francs CFA (XOF), stockés en entiers** : le franc CFA n'a pas de centimes, et un entier évite les erreurs d'arrondi des décimaux flottants (0,1 + 0,2 ≠ 0,3), qui feraient diverger deux sommes censées être égales.

`montant_xof` existe dans deux tables pour deux raisons différentes :
- `lignes_commande.montant_xof` : la valeur **commandée**. Elle fait foi pour le chiffre d'affaires.
- `paiements.montant_xof` : la valeur **encaissée**. Elle fait foi pour la trésorerie.

En cas d'écart, on ne corrige pas l'une avec l'autre : on le mesure (CA commandé vs CA encaissé), c'est le sujet de la question bonus du chapitre 5.

## 6. Règles métier (réalisme de la « vérité »)

- **Villes** : une vingtaine, Dakar environ un tiers des clients, quelques grandes villes (Thiès, Touba, Saint-Louis, Kaolack, Ziguinchor, Mbour…), longue traîne. Tirage pondéré.
- **Produits** : 40, loi de type Zipf (quelques produits très populaires).
- **Clients** : quelques gros clients, beaucoup de petits ; une part non négligeable commande plusieurs fois.
- **Quantités** : 1 (55 %), 2 (25 %), puis décroissant jusqu'à 5.
- **Paiements** : un par commande ; ~2 % des commandes n'en ont aucun (réalisme métier, **pas** un défaut).
- **Dates** : aucune date future dans la « vérité » ; `date_commande` ≥ `date_inscription`.
- **Ordres de grandeur** pour `--rows N` : ~N/2,5 commandes, ~N/3 clients, 20 vendeurs, 40 produits, ~10 % des commandes livrées reçoivent un avis (≈ N/33 avis), ~2N événements de navigation.

## 7. Types attendus dans `processed`

| Type du contrat | CSV | Parquet |
|---|---|---|
| entier | texte numérique | `int64` |
| date | `AAAA-MM-JJ` | `date` / `datetime64` |
| horodatage | `AAAA-MM-JJ HH:MM:SS` | `datetime64[ns]` |
| booléen | `True`/`False` | `bool` |
| texte | UTF-8 | `string` |

## 8. Invariants vérifiés par les tests

- Clés primaires uniques dans chaque table.
- Aucune clé étrangère orpheline dans `processed`.
- `montant_xof` (lignes) = `quantite` × `prix_unitaire_xof`.
- `date_commande` ≥ `date_inscription` ; aucune date future.
- Un avis ne pointe que vers un produit de sa commande.
- Pour chaque table : brut = accepté + rejeté.
