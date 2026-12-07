# flatwatch

Henter nye Flatfox-annoncer hvert 10. minut, scorer dem med flatscore.py og sender en notifikation til din telefon via ntfy. Den sender aldrig noget til Flatfox.

Du får besked når en annonce scorer 55 eller mere og ikke falder på et hårdt filter (husleje over 2.500, under 2 værelser, under 45 m², ingen opvaskemaskine, indflytning efter 1. juni 2027, midlertidig). Tausch og korttidsleje frasorteres på tekst. Score 70 og op kommer som SEND, 55-69 som Tjek.

Notifikationen er ren tekst. Titlen er "🏠 79/100 · SEND" eller "🔍 62/100 · Tjek". Beskeden består af blokke med en tom linje imellem (tomme blokke udelades): adresse; en linje med husleje, værelser, m² og etage ("CHF 2'189 · 2.5 Zi · 62 m² · 2. sal"); plusser (➕); minusser (➖); advarsler og prioritetslås (⚠️); rejsetid og afstand til HB ("dig 15 min · Katharina 28 min · HB 1.2 km", "rejsetid ukendt · HB ?" hvis noget mangler; HB-afstanden står altid, også når et plus eller minus nævner den); og, hvis annoncen kræver kodeord eller nævner møbler, kodeordet (✉️), en møbellinje og et kort udkast til beskeden.

Plusser og minusser udledes af scorens dele: en del med rå score på 0,75 eller mere er et plus, 0,40 eller mindre er et minus, ellers står den ikke. Samlede dele (beliggenhed = område + rejsetid, standard = vaskemaskine + udlejer) vurderes pr. delsignal. Opvaskemaskine og elevator er plusser, når de er der. Højst fem af hver, stærkest først (delens vægt gange afstanden fra grænsen). Point pr. del (ud af delens maks) står ikke i beskeden, men kun i loggen: `run()` og `--preview` printer en linje "Point:" for hver annonce, der giver besked. Et tryk på notifikationen åbner hele beskeden i ntfy-appen; knappen "Åbn på Flatfox" åbner annoncen.

Vil du se, hvordan én bestemt annonce ville se ud, så kør `python flatwatch.py --preview <pk>`: den henter annoncen, slår rejsetid op (i en kopi af cachen), og printer verdict, titel, besked, link og pointlinjen, også hvis annoncen scorer skip eller falder på et hårdt filter (så står de hårde filtre også). Den sender intet og gemmer hverken `seen.json` eller `commute.json`.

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

Filtre og områder ligger i `config.json` (søgeområde, rum, maks pris, Kreis 5 på 55, alle andre områder på 40). Søgeboksen går østpå til længdegrad 8,60 og nordpå til breddegrad 47,41, så den dækker hele cirklen på 3 km om Zürich HB. Områder uden for de etablerede (Wiedikon, Alt-Wiedikon, Enge, Altstetten, Kreis 4) scorer lavere, men er ikke længere et hårdt filter; grænsen på 30 minutters rejsetid er det, der frasorterer de fjerne. Vægte og tærskler ligger i `flatscore.py`. Husleje scorer to gange: pr. m² (vægt 15) og absolut (del "husleje", vægt 20): fuld score til og med CHF 2.000 (`rent_full_chf`), lineært ned til 0 ved loftet på CHF 2.500 (`rent_cap_chf`), neutral uden husleje; en husleje tæt på loftet er altså en ulempe, der kan vælte SEND til Tjek. Etage: 2. sal og op med elevator giver fuld score; uden elevator er 2. sal bedst og scoren falder højere op. Rejsetid med offentlig transport (ankomst kl. 08:00 på næste tirsdag, fra transport.opendata.ch) slås kun op for annoncer, der ellers ville give besked, og caches i `state/commute.json`. Over 30 minutter til enten dit kontor eller Katharinas er et hårdt filter (`max_commute_min` i `flatscore.py`, kan overstyres under `score.hard_filters` i `config.json`). Mislykkes opslaget, får du en advarsel i stedet for et filter. Afstanden til Zürich HB måles i luftlinje fra annoncens koordinater (ingen API) og tæller 10 af 130 i vægtene: fuld score til og med 1,5 km, lineært ned til 0 ved 3,0 km, og uden koordinater neutral score plus en advarsel. Over 3,0 km er et hårdt filter (`max_hb_km` i `flatscore.py`, kan overstyres under `score.hard_filters` i `config.json`); præcis 3,0 km er stadig med, og manglende koordinater frasorteres ikke. Grænserne for scoren er `distance.full_km` og `distance.zero_km` i `flatscore.py`; de kan overstyres under `score.distance` i `config.json`, hvor HB's koordinater (`hb`) også står. Kontorernes koordinater står under `commute` i `config.json`: dit kontor er Manessestrasse i Zürich uden husnummer (gadens adresse-hit), Katharinas er Pfingstweidstrasse 60.

Fejler Flatfox-kaldet, får du én notifikation om dagen og kørslen står rød i Actions.

GitHub slår planlagte workflows fra efter 60 dages inaktivitet i repoet. Kommer der en mail om det, så tænd den igen under Actions.
