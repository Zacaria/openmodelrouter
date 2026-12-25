# Règles colis

## Tarifs
Poids volumétrique exact en kg : longueur × largeur × hauteur en cm / 5000. Poids facturable : maximum du poids réel et du poids volumétrique. Le tarif de base dépend de la zone et du transporteur ; au-delà de 1 kg, ajouter le tarif par kg de l'excédent. La promotion en pourcentage réduit uniquement le tarif de base, jamais les suppléments. La surcharge carburant s'applique à la base réduite : rapid 12 %, eco 6 %, heavy 15 %. Ajouter ensuite 7,50 EUR pour fragile et 11,00 EUR pour les codes postaux commençant par 200, 201, 202, 974 ou 976, sans réduction. Arrondir le total à deux décimales en ROUND_HALF_UP.

## Routage
Poids facturable maximum inclus : rapid 20,0 kg, eco 30,0 kg, heavy 120,0 kg. À partir de 16:00 heure locale incluse, l'enlèvement passe au jour ouvré suivant. Samedi, dimanche et jours fériés 2026 suivants ne sont pas ouvrés : 01-01, 04-06, 05-01, 05-08, 07-14, 11-11 et 12-25. Avancer jusqu'à un vrai jour ouvré, y compris si un jour férié précède un week-end. Les délais de transit en jours ouvrés figurent dans le catalogue.

## Journal
Les scans indiquent un poids en kg ou g ; convertir les grammes en divisant par 1000,0. Signaler weight_mismatch si abs(poids scan en kg - poids manifeste) / poids manifeste > 0,05 ; 5 % est toléré. La clé de déduplication est (tracking_id, status, hub_code, date) : une nouvelle tentative à une autre date ou dans un autre centre est conservée ; un doublon exact émet duplicate_scan.
