# Superposition saisonniere actions

Ce programme compare, pour n'importe quel ticker disponible sur Yahoo Finance,
le mois courant et le mois suivant avec les memes deux mois des annees
precedentes. Il superpose les courbes normalisees, calcule une moyenne
saisonniere et propose:

- une fenetre d'achat puis vente (`LONG`);
- une fenetre de short puis couverture (`SHORT`).

Les signaux sont statistiques. Ils ne sont pas des conseils financiers.

## Installation

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Utilisation

Application web locale:

```bash
source .venv/bin/activate
python app.py
```

Puis ouvre:

```text
http://127.0.0.1:5050
```

Analyse avec la date d'aujourd'hui:

```bash
python seasonal_overlay.py AAPL
```

Reproduire ton exemple avec mai + juin 2025:

```bash
python seasonal_overlay.py AAPL --as-of 2025-05-16 --years 10
```

Changer la duree des trades cherches:

```bash
python seasonal_overlay.py TSLA --min-window 3 --max-window 20
```

## Sorties

Le script cree un dossier `output/` avec:

- un graphique HTML interactif;
- un CSV des signaux;
- un CSV des courbes normalisees;
- un CSV qui relie chaque jour de bourse a sa date historique.

## TradingView

Dans l'application web, lance une analyse puis utilise le panneau `TradingView`.
Le bouton `Copier` place dans le presse-papiers un Pine Script pret a coller:

1. Ouvre TradingView sur le ticker analyse.
2. Ouvre `Pine Editor`.
3. Colle le script.
4. Clique `Add to chart`.
5. Cree des alertes TradingView avec les conditions `LONG entree`,
   `LONG sortie`, `SHORT entree` ou `SHORT couverture`.

## Methode

1. Le script telecharge les prix ajustes avec `yfinance`.
2. Pour chaque annee, il prend le mois courant et le mois suivant.
3. Chaque courbe est transformee en performance depuis le premier jour de la
   fenetre.
4. Les courbes sont superposees et une moyenne saisonniere est calculee.
5. Le programme teste plusieurs fenetres d'entree/sortie.
6. Il retient la meilleure fenetre long et la meilleure fenetre short selon le
   rendement moyen, le taux de reussite historique et le drawdown saisonnier.

## Lecture des signaux

Exemple de colonnes dans le CSV des signaux:

- `side`: `LONG` ou `SHORT`;
- `entry_month_day`: date saisonniere d'entree, au format mois-jour;
- `exit_month_day`: date saisonniere de sortie;
- `expected_return_pct`: rendement moyen historique de la fenetre;
- `historical_win_rate_pct`: pourcentage d'annees ou la fenetre a fonctionne;
- `seasonal_max_drawdown_pct`: drawdown observe sur la moyenne saisonniere.

Avant de trader, il faut filtrer avec la tendance actuelle, les volumes, les
resultats trimestriels, les nouvelles importantes et une taille de position
raisonnable.
