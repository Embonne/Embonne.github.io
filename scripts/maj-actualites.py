#!/usr/bin/env python3
"""Met à jour actualites.json à partir des flux RSS/Atom des sources suivies.

Bibliothèque standard uniquement. Tolère l'échec d'un flux : il est signalé
sur stderr et les autres sources sont quand même traitées.
"""
import json
import re
import sys
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

# Sources suivies par le site EmBonne.
# CNRS, CEA, ESA, NASA et The Conversation : flux vérifiés le 27/12/2026.
# Pour la Science, Sciences et Avenir, Futura : URLs RSS publiques connues,
# non téléchargeables depuis la machine de test (proxy), à confirmer au
# premier passage du workflow GitHub Actions ; un échec est toléré.
FLUX = [
    ("CNRS Le Journal", "https://lejournal.cnrs.fr/rss.xml"),
    ("CEA", "https://www.cea.fr/_layouts/15/i2i/web/ceasrchrss.ashx"
            "?pid=3748&wid=g_9cac7691_a0b2_4e18_850e_0aeff2541696"),
    ("ESA", "https://www.esa.int/rssfeed/TopNews"),
    ("NASA", "https://www.nasa.gov/feed/"),
    ("Pour la Science", "https://www.pourlascience.fr/rss.xml"),
    ("Sciences et Avenir", "https://www.sciencesetavenir.fr/rss.xml"),
    ("Futura Sciences", "https://www.futura-sciences.com/rss/actualites.xml"),
    ("The Conversation", "https://theconversation.com/fr/articles.atom"),
]

MAX_PAR_FLUX = 15
MAX_PAR_SOURCE = 6  # évite qu'une source très prolifique écrase les autres
MAX_ARTICLES = 30

# Ordre = priorité de classement (du plus spécifique au plus général).
DOMAINES = [
    ("Médecine", ["medecine", "medical", "sante", "cancer", "vaccin", "virus",
                  "bacterie", "maladie", "patient", "hopital", "therapie",
                  "antibiotique", "tumeur", "chirurgie", "clinique",
                  "health", "disease", "clinical", "brain"]),
    ("Mathématiques", ["mathematique", "maths", "geometrie", "algebre",
                       "probabilite", "statistique", "theoreme", "equation",
                       "nombre premier", "mathematics", "theorem"]),
    ("Informatique", ["informatique", "intelligence artificielle", " ia ",
                      "algorithme", "ordinateur", "logiciel", "numerique",
                      "donnees", "cyber", "robot", "programmation",
                      "computer", "software", "artificial intelligence",
                      "machine learning", "data"]),
    ("Chimie", ["chimie", "chimique", "molecule", "atome", "reaction",
                "catalyse", "synthese", "electrolyse", "hydrogene",
                "chemistry", "chemical", "molecular"]),
    ("Physique", ["physique", "quantique", "particule", "energie", "plasma",
                  "fusion", "laser", "optique", "espace", "astronomie",
                  "planete", "etoile", "galaxie", "telescope", "satellite",
                  "sonde", "mars", "lune", "physics", "quantum", "space",
                  "nasa", "esa", "orbit", "rocket", "telescope"]),
]

ATOM = "{http://www.w3.org/2005/Atom}"


def normaliser(texte):
    texte = unicodedata.normalize("NFKD", texte or "")
    texte = "".join(c for c in texte if not unicodedata.combining(c))
    return " " + texte.lower() + " "


# Titres hors science (flux généralistes type The Conversation) : écartés.
HORS_SCIENCE = ["politique", "guerre", "conflit", "election", "journalisme",
                "presse locale", "gouvernement", "president", "ministre",
                "economie", "bourse", "football", "cinema", "litterature"]

def classer(titre, resume="", lien=""):
    # Le titre seul décide : les résumés contiennent trop de mots parasites.
    texte = normaliser(titre)
    # Indices de rubrique dans l'URL (Futura, Sciences et Avenir...).
    if "/sante/" in lien:
        return "Médecine"
    if "/tech/" in lien:
        return "Informatique"
    for domaine, mots in DOMAINES:
        if any(mot in texte for mot in mots):
            return domaine
    return "Sciences"


def parser_date(brute):
    if not brute:
        return None
    brute = brute.strip()
    try:  # RFC 822 (RSS)
        dt = parsedate_to_datetime(brute)
    except (TypeError, ValueError):
        try:  # ISO 8601 (Atom)
            dt = datetime.fromisoformat(brute.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def texte(element, chemin):
    enfant = element.find(chemin)
    if enfant is None or enfant.text is None:
        return ""
    return re.sub(r"\s+", " ", enfant.text).strip()


def articles_rss(racine, source):
    for item in racine.iter("item"):
        titre = texte(item, "title")
        lien = texte(item, "link")
        date = parser_date(texte(item, "pubDate"))
        resume = re.sub(r"<[^>]+>", " ", texte(item, "description"))
        if titre and lien:
            yield titre, lien, date, resume


def articles_atom(racine, source):
    for entree in racine.iter(ATOM + "entry"):
        titre = texte(entree, ATOM + "title")
        lien = ""
        for l in entree.findall(ATOM + "link"):
            if l.get("rel") in (None, "alternate"):
                lien = l.get("href", "")
                break
        date = parser_date(texte(entree, ATOM + "published")
                           or texte(entree, ATOM + "updated"))
        resume = re.sub(r"<[^>]+>", " ", texte(entree, ATOM + "summary"))
        if titre and lien:
            yield titre, lien, date, resume


def lire_flux(source, url):
    requete = urllib.request.Request(url, headers={
        "User-Agent": "EmBonne-actualites/1.0 (+https://embonne.github.io)",
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml",
    })
    with urllib.request.urlopen(requete, timeout=30) as reponse:
        donnees = reponse.read()
    racine = ET.fromstring(donnees)
    if racine.tag.endswith("feed"):
        generateur = articles_atom(racine, source)
    else:
        generateur = articles_rss(racine, source)
    articles = []
    for titre, lien, date, resume in generateur:
        if source == "The Conversation" and any(
                mot in normaliser(titre) for mot in HORS_SCIENCE):
            continue
        articles.append({
            "titre": titre,
            "lien": lien,
            "date": date.isoformat() if date else None,
            "_tri": date or datetime.min.replace(tzinfo=timezone.utc),
            "source": source,
            "domaine": classer(titre, resume, lien),
        })
        if len(articles) >= MAX_PAR_FLUX:
            break
    return articles


def main():
    tous = []
    for source, url in FLUX:
        try:
            trouves = lire_flux(source, url)
            print(f"{source} : {len(trouves)} article(s)")
            tous.extend(trouves)
        except Exception as erreur:  # un flux en panne ne bloque pas les autres
            print(f"AVERTISSEMENT {source} ({url}) : {erreur}", file=sys.stderr)

    vus = set()
    par_source = {}
    uniques = []
    for article in sorted(tous, key=lambda a: a["_tri"], reverse=True):
        if article["lien"] in vus:
            continue
        if par_source.get(article["source"], 0) >= MAX_PAR_SOURCE:
            continue
        vus.add(article["lien"])
        par_source[article["source"]] = par_source.get(article["source"], 0) + 1
        del article["_tri"]
        uniques.append(article)
        if len(uniques) >= MAX_ARTICLES:
            break

    sortie = {
        "mis_a_jour": datetime.now(timezone.utc).isoformat(),
        "articles": uniques,
    }
    chemin = Path(__file__).resolve().parent.parent / "actualites.json"
    chemin.write_text(json.dumps(sortie, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    print(f"{len(uniques)} article(s) écrits dans {chemin}")


if __name__ == "__main__":
    main()
