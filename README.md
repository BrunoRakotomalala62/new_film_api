# Film API

API REST (FastAPI) pour chercher des films — titre, année, affiche — et les
télécharger directement sur l'appareil du client (téléphone ou PC).

| Méthode | Route | Rôle |
| --- | --- | --- |
| GET | `/api/search?q=monstres` | Recherche de films avec affiches (thumbnails), paginée |
| GET | `/api/download/{id}` | Renvoie le film en flux : le navigateur l'enregistre sur l'appareil |
| GET | `/api/health` | État du service |
| GET | `/` | Page de démonstration (recherche, « Charger plus », lien Télécharger) |
| GET | `/docs` | Documentation interactive (Swagger / OpenAPI) |

## Sources de données et droits

Le catalogue de French-Stream n'est pas une source autorisée : l'API interroge
des sources libres à la place, avec les routes demandées.

- **Internet Archive** (sans clé) — recherche dans la collection
  `moviesandfilms`. Un résultat n'est marqué `downloadable: true` que si
  l'élément porte une licence vérifiable : un acte Creative Commons dans son
  champ `licenseurl` (domaine public ou licence CC). Les autres résultats
  restent consultables (lien vers leur fiche), mais la route de téléchargement
  les refuse. Le champ `license` de chaque résultat donne l'URL de la licence.
- **TMDB** (optionnel, `TMDB_API_KEY`) — métadonnées et affiches de tous les
  films. TMDB ne fournit pas de fichiers : ses résultats sont marqués
  `downloadable: false`.

## Où arrive le fichier téléchargé

`GET /api/download/{id}` renvoie le film en flux avec l'en-tête
`Content-Disposition: attachment`. Le navigateur du client (téléphone ou PC)
l'enregistre dans **son propre dossier de téléchargements** : rien n'est écrit
sur la machine qui héberge l'API.

## Démarrage

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # facultatif : réglages
uvicorn app.main:app --reload --port 8123
```

- API : `http://127.0.0.1:8123`
- Page de démo : `http://127.0.0.1:8123/`
- Docs : `http://127.0.0.1:8123/docs`

## Configuration (`.env`)

| Variable | Défaut | Description |
| --- | --- | --- |
| `TMDB_API_KEY` | *(vide)* | Clé API TMDB gratuite (https://www.themoviedb.org/settings/api) |
| `TMDB_LANGUAGE` | `fr-FR` | Langue des résultats TMDB |

## Exemples

### Recherche

```bash
curl "http://127.0.0.1:8123/api/search?q=betty%20boop&page=1"
```

```json
{
  "query": "betty boop",
  "page": 1,
  "limit": 20,
  "count": 20,
  "total": 42,
  "results": [
    {
      "id": "archive:betty-boop-1970s-redrawn-colorizations",
      "source": "archive",
      "title": "Betty Boop (1970's, Redrawn colorizations)",
      "year": null,
      "poster": "https://archive.org/services/img/betty-boop-1970s-redrawn-colorizations",
      "page_url": "https://archive.org/details/betty-boop-1970s-redrawn-colorizations",
      "downloadable": true,
      "license": "http://creativecommons.org/publicdomain/mark/1.0/"
    }
  ]
}
```

Paramètres : `q` (obligatoire), `page` (défaut 1), `limit` (1–50, défaut 20),
`source` (`auto` par défaut, `archive`, `tmdb`).

Avec `source=auto`, les résultats Internet Archive sont affichés en premier,
puis ceux de TMDB si une clé est configurée. La page de démo ajoute les
résultats suivants (« Charger plus de résultats ») au fur et à mesure.

### Téléchargement

```bash
# en ligne de commande : -J enregistre sous le nom du film, -O écrit le fichier
curl -OJ "http://127.0.0.1:8123/api/download/archive:betty-boop-for-president-1932"
```

La réponse est le fichier lui-même :

```
HTTP/1.1 200 OK
content-type: video/mp4
content-disposition: attachment; filename="Betty Boop for President (1932).mp4"; filename*=UTF-8''Betty%20Boop%20for%20President%20%281932%29.mp4
content-length: 37281927
```

- Dans un navigateur (page de démo ou lien direct), le fichier part dans le
  dossier de téléchargements de l'appareil (téléphone ou PC) ; la page reste
  ouverte.
- L'identifiant est celui renvoyé par `/api/search` (`archive:<identifiant>`).
- Refus : `403` si les droits ne sont pas vérifiés (pas de licence Creative
  Commons dans les métadonnées) ou si l'élément n'est pas dans la collection,
  `404` si le film est inconnu, `422` si l'identifiant est invalide.
- Sécurité : seul un identifiant du catalogue est accepté (jamais une URL ni un
  chemin fourni par le client) ; l'URL du fichier est résolue côté serveur à
  partir des métadonnées Internet Archive.

## Tests

```bash
pip install pytest
pytest
```

## Structure du projet

```
film-api/
├── app/
│   ├── main.py              # application FastAPI, page de démo, /api/health
│   ├── config.py            # réglages (.env / variables d'environnement)
│   ├── schemas.py           # modèles de réponse (Pydantic)
│   ├── providers/
│   │   ├── archive.py       # recherche + droits + résolution du fichier (Internet Archive)
│   │   └── tmdb.py          # recherche TMDB (optionnel)
│   ├── routers/
│   │   ├── search.py        # GET /api/search
│   │   └── download.py      # GET /api/download/{id} (flux vers le navigateur)
│   └── static/index.html    # page de démonstration
├── tests/test_api.py
├── requirements.txt
├── .env.example
└── README.md
```
