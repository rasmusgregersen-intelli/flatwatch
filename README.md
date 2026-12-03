# flatwatch

Henter nye Flatfox-annoncer hvert 10. minut, scorer dem med flatscore.py og sender en notifikation til din telefon via ntfy. Den sender aldrig noget til Flatfox.

Du får besked når en annonce scorer 55 eller mere og ikke falder på et hårdt filter (husleje over 2.500, under 2 værelser, under 45 m², ingen opvaskemaskine, forkert område, indflytning efter 1. juni 2027, midlertidig). Tausch og korttidsleje frasorteres på tekst. Score 70 og op kommer som SEND, 55-69 som Tjek.

Hver notifikation har en linje "Point:" med annoncens point på balkon, beliggenhed, HB-afstand, pris, størrelse, etage, indflytning, bygning og standard, hver ud af delens maks (ud fra vægtene i `flatscore.py`). Et tryk på notifikationen åbner hele beskeden i ntfy-appen; knappen "Åbn på Flatfox" åbner annoncen.

Hvis annoncen kræver et kodeord (som IWILLVISIT) eller nævner møbler, står det i notifikationen sammen med et kort udkast til beskeden. Udkastet er et tillæg, du sætter foran din gemte standardbesked.

## Opsætning

1. Lav dit eget ntfy-topic: `python3 -c "import secrets;print('flatfox-'+secrets.token_urlsafe(16))"`. Installer ntfy-appen og abonnér på det navn.
2. Opret et repo på GitHub og læg alle filerne i denne mappe i roden, inklusive `.github/`. Public repo har ubegrænset gratis køretid. Et privat repo har 2.000 minutter om måneden, og så skal cron i `.github/workflows/flatwatch.yml` ændres til `*/30`.
3. Under Settings, Secrets and variables, Actions: opret en secret med navnet `NTFY_TOPIC` og dit topic som værdi. Topic'et må ikke stå i koden.
4. Under Actions, vælg flatwatch, Run workflow, mode `test-notify`. Telefonen skal bippe.
5. Kør igen med mode `dump`. Logfilen viser, hvad Flatfox returnerer. Send mig outputtet, hvis noget ser forkert ud, for søgeparametrene i `config.json` er ikke testet mod live-API'et.
6. Kør med mode `dry-run` og kig på, hvad der ville være sendt.
7. Vil du teste forløbet telefon, Flatfox og besked med rigtige annoncer, så kør mode `test-listing`: den sender op til to nuværende annoncer (den bedst scorende og den bedste med kodeord eller møbler) med "TEST" foran titlen og rører ikke state, så intet bliver markeret som set.
8. Første rigtige kørsel markerer alle eksisterende annoncer som set og sender én besked om, at watcheren er i gang. Derefter får du kun nye.

## Justering

Filtre og områder ligger i `config.json` (søgeområde, rum, maks pris, Kreis 5 på 55) og i `flatscore.py` (vægte og tærskler). Rejsetid med offentlig transport (ankomst kl. 08:00 på næste tirsdag, fra transport.opendata.ch) slås kun op for annoncer, der ellers ville give besked, og caches i `state/commute.json`. Over 30 minutter til enten dit kontor eller Katharinas er et hårdt filter (`max_commute_min` i `flatscore.py`, kan overstyres under `score.hard_filters` i `config.json`). Mislykkes opslaget, får du en advarsel i stedet for et filter. Afstanden til Zürich HB måles i luftlinje fra annoncens koordinater (ingen API) og tæller 10 af 110 i vægtene: fuld score til og med 2,5 km, lineært ned til 0 ved 4,0 km, og uden koordinater neutral score plus en advarsel. Grænserne er `distance.full_km` og `distance.zero_km` i `flatscore.py`; de kan overstyres under `score.distance` i `config.json`, hvor HB's koordinater (`hb`) også står. Kontorernes koordinater står under `commute` i `config.json`: dit kontor er Manessestrasse i Zürich uden husnummer (gadens adresse-hit), Katharinas er Pfingstweidstrasse 60.

Fejler Flatfox-kaldet, får du én notifikation om dagen og kørslen står rød i Actions.

GitHub slår planlagte workflows fra efter 60 dages inaktivitet i repoet. Kommer der en mail om det, så tænd den igen under Actions.
