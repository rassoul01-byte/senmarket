# Commandes shell : ce qu'elles font, pourquoi, leur limite

Script : `scripts/analyse.sh AAAA-MM-JJ`. Il lit `data/raw/date=.../` (jamais modifiée) et écrit **uniquement** dans
`reports/shell/date=.../` (`rapport_shell.txt` par `>`, `rapport_shell.err` par `2>`).

```bash
./scripts/analyse.sh 2026-10-29
```

## Les commandes, une par une

| Commande | Ce qu'elle fait | Pourquoi c'est utile | Sa limite |
|---|---|---|---|
| `set -Eeuo pipefail` | Arrête le script à la première erreur (`-e`), refuse une variable non définie (`-u`), fait échouer un pipeline dont un maillon échoue (`pipefail`). | Un script qui continue après une erreur produit un rapport faux sans le dire. | `-e` est ignoré dans une fonction appelée dans un `if` ou avec `||` ; `pipefail` transforme un `head` qui ferme tôt en erreur SIGPIPE (code 141). Voir « Pièges rencontrés ». |
| `RUN_DATE="${1:?Usage: ./analyse.sh AAAA-MM-JJ}"` | Lit le premier argument ; s'il manque, affiche le message d'usage et arrête. | Échoue tout de suite et clairement plutôt que de chercher `date=` avec une date vide. | Ne vérifie pas le format : c'est la ligne suivante (`[[ ... =~ ... ]]` + `date -d`) qui s'en charge. |
| `wc -l < lignes_commande.csv` (puis `- 1`) | Compte les retours à la ligne ; on retranche l'en-tête. | Réponse instantanée à « combien de lignes ? », sans charger le fichier en mémoire. | Compte des **lignes physiques**, pas des enregistrements : un champ entre guillemets contenant un retour à la ligne fausserait le résultat. Le fichier doit se terminer par un retour à la ligne. |
| `grep -c "ERROR" senmarket.log \|\| true` | Compte les lignes qui contiennent `ERROR`. | Premier indice de la santé d'une ingestion. | `grep -c` renvoie le **code 1 quand il y a 0 correspondance** : sans `\|\| true`, `set -e` arrêterait le script alors que « 0 erreur » est une bonne nouvelle. Compte aussi une ligne qui contient « ERROR » dans un message sans être une erreur. |
| `awk -F',' 'NR==1 { for (i=1;i<=NF;i++) if ($i=="ville") c=i; next } { print $c }'` | Repère la colonne **par son nom** dans l'en-tête, puis l'affiche pour chaque ligne. | Résiste à un changement d'ordre des colonnes ; échoue avec un message si la colonne n'existe pas. | Coupe **bêtement** sur la virgule : un champ entre guillemets contenant une virgule (`"Dakar, Plateau"`) décale toutes les colonnes suivantes. |
| `sort \| uniq -c \| sort -rn \| head -n 10` | Trie, regroupe les doublons en les comptant, trie par fréquence décroissante, garde 10 lignes. | Distribution d'une colonne en une ligne. Les valeurs vides apparaissent (je les nomme `(vide)`) : premier indice des valeurs manquantes. | `uniq` ne regroupe que des lignes **voisines**, d'où le premier `sort`. Les variantes d'écriture (`Dakar`, `dakar`, `Dakar `) sont comptées comme des villes différentes. |
| `awk ... $c ~ /^-?[0-9]+$/ { print $c+0 } \| sort -rn \| awk 'NR<=5'` | Extrait les montants **numériques** puis garde les 5 plus grands. | Voir la distribution **avant** de choisir un seuil. | Ignore tout ce qui n'est pas un entier pur. |
| `awk -v seuil=... '$c+0 > seuil { print $k, $c }'` | Affiche les lignes dont le montant dépasse le seuil, avec leur identifiant. | Repère les montants aberrants sans Pandas. | `$c+0` force une lecture numérique mais awk s'arrête au premier caractère non numérique : **« 45 000 FCFA » vaut 45**. Un montant en texte ne sera donc jamais vu comme aberrant, et un montant vide vaut 0. Le script compte ces cas séparément (point 4c). |
| `cmd > fichier 2> erreurs` | Sépare résultats et erreurs dans deux fichiers. | Un rapport propre et un journal d'erreurs auditable. | `>` **écrase** sans prévenir : la destination est toujours dans `reports/shell/`, jamais à côté des données (le script refuse tout dossier de rapport placé sous `data/`). |

### Choix du seuil des montants aberrants : 10 000 000 XOF
La distribution observée (point 4a et « plus grand montant sous le seuil ») : sur la partition de 10 000 lignes, le plus gros montant **normal** est **2 168 232 XOF**
(au plus 5 unités × 500 000 × 1,10 de promotion), alors que les valeurs injectées valent au minimum 99 999 999. Tout seuil entre 3 000 000 et 99 999 998 sépare parfaitement les deux ;
10 000 000 est une valeur ronde, plus de 4 fois supérieure à tout montant normal, donc robuste à un catalogue légèrement plus cher.

## Résultat shell / résultat Pandas (partition `2026-10-29`, 10 000 lignes, tous les défauts)

| Point | Shell (`analyse.sh`) | Pandas | Concorde |
|---|---|---|---|
| 1. Lignes de `lignes_commande.csv` | 10 500 | `len(pd.read_csv(...))` = 10 500 | oui |
| 3. Dakar | 1 073 | 1 073 | oui |
| 3. Valeurs vides de `ville` | 267 | `isna().sum()` = 267 | oui |
| 3. Thiès / Touba / Kaolack | 252 / 224 / 204 | 252 / 224 / 204 | oui |
| 3. Saint-Louis / Mbour / Ziguinchor | 195 / 159 / 156 | 195 / 159 / 156 | oui |
| 3. Rufisque / Louga | 122 / 93 | 122 / 93 | oui |
| 4. Montants > 10 000 000 | 100 | 100 | oui |
| 4c. Montants vides / en texte | 800 / 300 | 800 / 300 | oui |

`tests/test_analyse_shell.py` rejoue ces comparaisons automatiquement (shell contre Pandas, sur une partition générée à la volée).

## Pièges rencontrés en écrivant le script

1. **Code de retour 141 (SIGPIPE).** Avec `pipefail`, `sort -rn | head -n 5` sur 10 000 lignes fait échouer le script : `head` se ferme après 5 lignes, `sort` écrit dans un tube fermé et reçoit SIGPIPE. Corrigé en lisant tout avec `awk 'NR<=5'` là où la sortie est grande ; `head` reste sans risque quand la sortie tient dans le tampon du tube (≈ 20 villes).
2. **`grep -c` avec 0 correspondance** renvoie 1 : ajouter `|| true` (voir tableau).
3. **Le message d'erreur du `trap` finissait dans le fichier `.err`**, car la sortie d'erreur est redirigée dans la fonction `rapport`. Corrigé en gardant une copie de la vraie sortie d'erreur (`exec 3>&2`).

## Questions du chapitre 7

**Pourquoi vaut-il mieux repérer la colonne par son nom que par `$6` ?**
Un numéro fixe dépend de l'ordre des colonnes au moment où le script est écrit. Si une colonne est ajoutée, déplacée ou supprimée (ce que fait le défaut `colonne_manquante`), `$6` désigne en silence une autre colonne et le script produit un résultat faux sans erreur. Repérer la colonne par son nom dans l'en-tête fait deux choses : le script continue de marcher si l'ordre change, et il **échoue bruyamment** (« colonne ville introuvable ») si la colonne a disparu.

**Quand le shell ne suffit-il plus, et pourquoi passer à Pandas ?**
Dès que la tâche demande de **comprendre la structure** du CSV et pas seulement de compter des lignes : champs entre guillemets contenant des virgules, montants en texte (« 45 000 FCFA » lu comme 45), jointures entre fichiers, dates, agrégations par groupe, types, ou toute règle de nettoyage à tester. Le shell est excellent pour le premier coup d'œil en quelques secondes sans mémoire ; il n'a ni types, ni jointures, ni tests unitaires. Pandas lit proprement le CSV (guillemets, types), exprime la logique de manière lisible et testable, et permet de vérifier le résultat.
