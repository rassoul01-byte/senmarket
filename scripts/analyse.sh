#!/bin/bash
# Premier coup d'oeil shell sur une partition brute (chapitre 7).
#   Usage : ./scripts/analyse.sh AAAA-MM-JJ
# Lit data/raw/date=AAAA-MM-JJ/ (jamais modifiée) ; écrit UNIQUEMENT dans reports/shell/date=AAAA-MM-JJ/ :
#   rapport_shell.txt (résultats, redirection >) et rapport_shell.err (erreurs, redirection 2>).
set -Eeuo pipefail

RUN_DATE="${1:?Usage: ./analyse.sh AAAA-MM-JJ}"
SEUIL_ABERRANT=10000000   # XOF : au-dessus de toute ligne normale (au plus 5 x 500 000 = 2 500 000)

# --- validation de l'argument : on refuse tout ce qui n'est pas une date AAAA-MM-JJ valide
if [[ ! "$RUN_DATE" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || ! date -d "$RUN_DATE" >/dev/null 2>&1; then
    echo "Erreur : date invalide '$RUN_DATE' (attendu AAAA-MM-JJ)" >&2
    exit 1
fi

# --- emplacements : racine du dépôt, dossier de données (même règle que chemins.py), dossier de rapport
RACINE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DONNEES="${SENMARKET_DATA_DIR:-}"
if [[ -z "$DONNEES" && -f "$RACINE/.env" ]]; then
    DONNEES="$(grep -E '^SENMARKET_DATA_DIR=' "$RACINE/.env" | tail -n 1 | cut -d= -f2- || true)"
fi
DONNEES="${DONNEES:-data}"
[[ "$DONNEES" = /* ]] || DONNEES="$RACINE/$DONNEES"
RAW="$DONNEES/raw/date=$RUN_DATE"
RAPPORTS="${SENMARKET_REPORTS_DIR:-$RACINE/reports}/shell"
SORTIE="$RAPPORTS/date=$RUN_DATE"

# --- la partition doit exister : message clair, aucun dossier créé
if [[ ! -d "$RAW" ]]; then
    echo "Erreur : la partition brute '$RAW' n'existe pas." >&2
    echo "Génère-la avec : python scripts/run_pipeline.py --run-date $RUN_DATE --generer" >&2
    exit 1
fi
for f in lignes_commande.csv clients.csv senmarket.log; do
    if [[ ! -f "$RAW/$f" ]]; then
        echo "Erreur : fichier absent de la partition : $RAW/$f" >&2
        exit 1
    fi
done
# garde-fou : les sorties ne vont jamais dans les données sources
case "$SORTIE" in "$DONNEES"/*) echo "Erreur : le dossier de rapport ne doit pas être dans data/ ($SORTIE)" >&2; exit 1 ;; esac

mkdir -p "$SORTIE"
exec 3>&2   # copie de la vraie sortie d'erreur : dans rapport(), 2> est redirigé vers le fichier .err
trap 'echo "Échec de analyse.sh : voir $SORTIE/rapport_shell.err" >&3' ERR

rapport() {
    echo "== Rapport shell : partition date=$RUN_DATE =="
    echo

    # 1. Nombre de lignes de lignes_commande.csv (wc -l compte les retours à la ligne, on retranche l'en-tête)
    local lignes
    lignes=$(( $(wc -l < "$RAW/lignes_commande.csv") - 1 ))
    echo "1. Lignes de lignes_commande.csv (hors en-tête) : $lignes"

    # 2. Erreurs du journal (grep -c renvoie le code 1 s'il n'y a aucune correspondance : on l'autorise)
    local erreurs
    erreurs=$(grep -c "ERROR" "$RAW/senmarket.log" || true)
    echo "2. Lignes ERROR dans senmarket.log : $erreurs"
    echo

    # 3. Dix villes les plus fréquentes ; colonne repérée PAR SON NOM ; les valeurs vides sont comptées à part
    echo "3. Dix villes les plus fréquentes dans clients.csv (nombre de clients ; (vide) = ville manquante) :"
    awk -F',' 'NR==1 { for (i=1; i<=NF; i++) if ($i=="ville") c=i
                       if (!c) { print "colonne ville introuvable dans clients.csv" > "/dev/stderr"; exit 2 }
                       next }
               { v = $c; if (v == "") v = "(vide)"; print v }' "$RAW/clients.csv" \
        | sort | uniq -c | sort -rn | head -n 10
    echo

    # 4. Montants aberrants ; d'abord la distribution (les 5 plus grands montants lisibles) pour choisir le seuil
    echo "4. Montants de lignes_commande.csv"
    echo "   a) Les 5 plus grands montants numériques (pour justifier le seuil) :"
    awk -F',' 'NR==1 { for (i=1; i<=NF; i++) if ($i=="montant_xof") c=i
                       if (!c) { print "colonne montant_xof introuvable" > "/dev/stderr"; exit 2 }
                       next }
               $c ~ /^-?[0-9]+$/ { print $c+0 }' "$RAW/lignes_commande.csv" \
        | sort -rn | awk 'NR<=5 { print "      " $0 }'   # awk lit tout : pas de SIGPIPE comme avec head sous pipefail
    echo "      Plus grand montant sous le seuil de $SEUIL_ABERRANT XOF (le plus gros montant normal) :"
    awk -F',' -v seuil="$SEUIL_ABERRANT" 'NR==1 { for (i=1; i<=NF; i++) if ($i=="montant_xof") c=i; next }
               $c ~ /^-?[0-9]+$/ && $c+0 <= seuil && $c+0 > m { m = $c+0 }
               END { print "      " m+0 }' "$RAW/lignes_commande.csv"
    echo "   b) Lignes au-dessus du seuil de $SEUIL_ABERRANT XOF (identifiant, montant) :"
    awk -F',' -v seuil="$SEUIL_ABERRANT" 'NR==1 { for (i=1; i<=NF; i++) { if ($i=="montant_xof") c=i; if ($i=="ligne_commande_id") k=i }
                       next }
               $c+0 > seuil { print $k, $c }' "$RAW/lignes_commande.csv" | sort > "$SORTIE/.aberrants.tmp"
    echo "      nombre : $(wc -l < "$SORTIE/.aberrants.tmp")  (cinq premières :)"
    head -n 5 "$SORTIE/.aberrants.tmp" | sed 's/^/      /'
    rm -f "$SORTIE/.aberrants.tmp"
    echo "   c) Limites du test numérique awk :"
    awk -F',' 'NR==1 { for (i=1; i<=NF; i++) if ($i=="montant_xof") c=i; next }
               $c == "" { vides++; next }
               $c !~ /^-?[0-9]+$/ { texte++ }
               END { printf "      montants vides : %d (invisibles pour le test)\n      montants en texte (ex. 45 000 FCFA) : %d (awk lit « 45 000 FCFA » comme 45)\n", vides+0, texte+0 }' "$RAW/lignes_commande.csv"
}

rapport > "$SORTIE/rapport_shell.txt" 2> "$SORTIE/rapport_shell.err"
cat "$SORTIE/rapport_shell.txt"
if [[ -s "$SORTIE/rapport_shell.err" ]]; then
    echo "Attention : des erreurs ont été écrites dans $SORTIE/rapport_shell.err" >&2
fi
echo "Rapport enregistré dans $SORTIE/rapport_shell.txt"
