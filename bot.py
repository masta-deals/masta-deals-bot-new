"""Masta Deals Bot (halbautomatisch)

Sucht Amazon.de-Angebote über die Creators API, filtert nach Rabatt,
vermeidet Doppelposts und schickt fertige Posts per Telegram an dich.
Du leitest sie mit einem Tipp in deinen WhatsApp-Kanal weiter.

Start:      python bot.py
Nur testen: python bot.py --dry-run   (druckt die Posts, sendet nichts)
"""
import html
import io
import json
import os
import random
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # ohne Pillow gibt es einfach den klassischen Post
    Image = None

from amazon_creatorsapi import AmazonCreatorsApi, Country
from amazon_creatorsapi.models import SearchItemsResource

# ----------------------------------------------------------------------
# Einstellungen (hier anpassen)
# ----------------------------------------------------------------------
PARTNER_TAG = os.environ.get("PARTNER_TAG") or "mikesaffili0f-21"

# Aussehen der Posts (nur dieses eine Wort ändern, um zwischen den Stilen zu wechseln):
#   "karte"      = flaches Bild (Foto links, Preis rechts), darunter nur der Link
#   "klassisch"  = Produktfoto, darunter der Text mit Preis (der alte Stand)
POST_STYLE = "karte"

# Black Friday Weeks: orange Umrandung um die Karte.
# Aus- und anschalten: True = mit grünem Rahmen, False = normaler grauer Rand
BLACK_FRIDAY_RAND = True
# Farben für den Rahmen: einfach einen Namen aus dieser Liste bei RAND_FARBE eintragen,
# zum Beispiel RAND_FARBE = "pink". Oder direkt einen eigenen Farbcode wie "#12ab34".
# Ganz bunt: RAND_FARBE = "regenbogen" (Farbverlauf einmal rund um die Karte).
# Festlich: RAND_FARBE = "weihnachten" (Tannenzweige mit bunten Lichtern und Weihnachtskugeln).
# Festlich, dünner: RAND_FARBE = "weihnachten2" (schmalere Girlande, verdeckt weniger vom Bild).
# Silvester: RAND_FARBE = "silvester" (Konfetti, Sterne und kleine Feuerwerke in den Ecken).
FARBEN = {
    "blau": "#1f6fe5",
    "hellblau": "#4db3ff",
    "marineblau": "#0d2b6b",
    "tuerkis": "#12b5b0",
    "gruen": "#0b3d2e",
    "hellgruen": "#2bb34a",
    "limette": "#9ad100",
    "gelb": "#ffc800",
    "gold": "#d4a017",
    "orange": "#ff7a00",
    "rot": "#d62828",
    "dunkelrot": "#8b1a1a",
    "pink": "#ff3d8b",
    "magenta": "#c2188f",
    "lila": "#6a2fb5",
    "braun": "#7a4a21",
    "grau": "#6b7280",
    "silber": "#b8bec8",
    "schwarz": "#111111",
}
RAND_FARBE = "silvester"  # Name aus der Liste oben, "regenbogen", "weihnachten", "weihnachten2", "silvester" oder eigener Code


_REGENBOGEN_CACHE: dict = {}


def _regenbogen_rand(card) -> None:
    """Malt einen Regenbogen-Rahmen: die Farbe wandert einmal rund um die Karte."""
    import colorsys
    import math

    w, h = card.size
    breite = 14
    if "bild" not in _REGENBOGEN_CACHE:
        bild = Image.new("RGB", (w, h))
        px = bild.load()
        cx, cy = w / 2, h / 2
        for y in range(h):
            for x in range(w):
                winkel = (math.atan2(y - cy, x - cx) / (2 * math.pi)) % 1.0
                r, g, b = colorsys.hsv_to_rgb(winkel, 0.9, 0.95)
                px[x, y] = (int(r * 255), int(g * 255), int(b * 255))
        _REGENBOGEN_CACHE["bild"] = bild
    maske = Image.new("L", (w, h), 255)
    ImageDraw.Draw(maske).rectangle((breite, breite, w - 1 - breite, h - 1 - breite), fill=0)
    card.paste(_REGENBOGEN_CACHE["bild"], (0, 0), maske)


def _weihnachts_rand(card, duenn: bool = False) -> None:
    """Weihnachtsrand: Tannengirlande mit bunten Lichtern und roten Kugeln in den Ecken.
    duenn=True: schmalere Girlande mit kleineren Lichtern, verdeckt weniger vom Bild."""
    import math

    S = 2  # doppelt so groß zeichnen, danach verkleinern: glatte Kanten
    w, h = card.size
    ov = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    g = ImageDraw.Draw(ov)
    rnd = random.Random(24)  # immer dasselbe Muster, Karten sehen einheitlich aus

    band = 8 if duenn else 13
    gruen_dunkel, gruen_mittel, gruen_hell = "#0f4d2a", "#1d7a3e", "#35a357"

    # 1) Dunkelgrünes Band rundherum
    g.rectangle((0, 0, w * S - 1, h * S - 1), outline=gruen_dunkel, width=band * S)

    # 2) Tannenzweige: kurze Nadeln, die schräg nach innen zeigen
    def nadeln(x, y, nx, ny, laenge):
        for winkel in (-48, -24, 0, 24, 48):
            a = math.radians(winkel)
            dx = nx * math.cos(a) - ny * math.sin(a)
            dy = nx * math.sin(a) + ny * math.cos(a)
            l = laenge * (1.0 - abs(winkel) / 140) * rnd.uniform(0.85, 1.1)
            farbe = rnd.choice((gruen_mittel, gruen_hell, gruen_mittel, gruen_dunkel))
            g.line((x * S, y * S, (x + dx * l) * S, (y + dy * l) * S), fill=farbe, width=int((1.9 if duenn else 3.2) * S))

    schritt = 21 if duenn else 17
    mitte = band - 2 if duenn else band - 3
    nl = 8 if duenn else 15  # Länge der Nadeln
    for x in range(10, w - 6, schritt):
        nadeln(x, mitte, 0, 1, nl)               # oben, Nadeln zeigen nach unten
        nadeln(x + 8, h - mitte, 0, -1, nl)      # unten
    for y in range(10, h - 6, schritt):
        nadeln(mitte, y, 1, 0, nl)               # links
        nadeln(w - mitte, y + 8, -1, 0, nl)      # rechts

    # 3) Lichterkette: bunte Lämpchen mit weichem Schein
    farben = ["#ff3b30", "#ffd60a", "#34c759", "#0a84ff", "#ff2d92", "#ff9f0a"]
    lichter = []
    mid = 3.5 if duenn else 5.5   # Abstand der Lichter vom Rand
    pos = 38
    i = 0
    while pos < w - 30:
        lichter.append((pos, mid, farben[i % len(farben)]))
        lichter.append((w - pos, h - mid, farben[(i + 3) % len(farben)]))
        pos += 46
        i += 1
    pos = 38
    i = 0
    while pos < h - 30:
        lichter.append((mid, pos, farben[(i + 2) % len(farben)]))
        lichter.append((w - mid, h - pos, farben[(i + 5) % len(farben)]))
        pos += 46
        i += 1
    k = 0.66 if duenn else 1.0   # Größe der Lämpchen
    for x, y, farbe in lichter:
        for r, a in ((11 * k, 60), (8.5 * k, 90)):
            rgb = tuple(int(farbe[k:k + 2], 16) for k in (1, 3, 5))
            g.ellipse(((x - r) * S, (y - r) * S, (x + r) * S, (y + r) * S), fill=rgb + (a,))
        g.ellipse(((x - 5 * k) * S, (y - 5 * k) * S, (x + 5 * k) * S, (y + 5 * k) * S), fill=farbe)
        g.ellipse(((x - 2.8 * k) * S, (y - 3.6 * k) * S, (x - 0.6 * k) * S, (y - 1.4 * k) * S), fill="#ffffffcc")

    # 4) Rote Beeren zwischen den Zweigen
    for x in ([] if duenn else range(52, w - 40, 138)):
        for (bx, by) in ((x, 9), (w - x, h - 9)):
            for dx, dy in ((0, 0), (5, 2), (2, 6)):
                g.ellipse(((bx + dx - 3) * S, (by + dy - 3) * S, (bx + dx + 3) * S, (by + dy + 3) * S), fill="#c1121f")

    # 5) Weihnachtskugeln in den Ecken (rot, gold-Kappe, Glanzpunkt)
    ecke = 17 if duenn else 24
    for cx, cy in ((ecke, ecke), (w - ecke, ecke), (ecke, h - ecke), (w - ecke, h - ecke)):
        r = 13 if duenn else 19
        g.rectangle(((cx - 4) * S, (cy - r - 6) * S, (cx + 4) * S, (cy - r + 2) * S), fill="#d4a017")
        g.ellipse(((cx - 3) * S, (cy - r - 12) * S, (cx + 3) * S, (cy - r - 6) * S), outline="#d4a017", width=2 * S)
        g.ellipse(((cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S), fill="#d62828", outline="#8b1a1a", width=2 * S)
        g.arc(((cx - r + 5) * S, (cy - r + 5) * S, (cx + r - 5) * S, (cy + r - 5) * S), 200, 290, fill="#ffd60a", width=2 * S)
        g.ellipse(((cx - r * 0.55) * S, (cy - r * 0.6) * S, (cx - r * 0.2) * S, (cy - r * 0.25) * S), fill="#ffffffd0")

    klein = ov.resize((w, h), Image.LANCZOS)
    card.paste(klein.convert("RGB"), (0, 0), klein.getchannel("A"))


def _silvester_rand(card) -> None:
    """Silvesterrand: nachtblaues Band mit Gold, Konfetti, Funkelsternen und kleinen Feuerwerken in den Ecken."""
    import math

    S = 2
    w, h = card.size
    ov = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    g = ImageDraw.Draw(ov)
    rnd = random.Random(31)

    band = 10
    # 1) Nachtblaues Band mit feiner goldener Innenlinie
    g.rectangle((0, 0, w * S - 1, h * S - 1), outline="#0a1233", width=band * S)
    g.rectangle(((band - 1) * S, (band - 1) * S, (w - band) * S, (h - band) * S), outline="#e0b33a", width=int(1.6 * S))

    def im_band():
        """Zufallspunkt im Band, leicht nach innen versetzt."""
        seite = rnd.choice("otul" + "otul" + "r")
        t = rnd.random()
        tief = rnd.uniform(1, 14)
        if seite == "o":
            return t * w, tief
        if seite == "u":
            return t * w, h - tief
        if seite == "l":
            return tief, t * h
        return w - tief, t * h

    # 2) Konfetti: kleine gedrehte Plättchen und Punkte
    farben = ["#ffd24a", "#c9d1dc", "#ff4fa3", "#35d0ff", "#9b5cff", "#ffffff", "#ff8a3d"]
    for _ in range(190):
        x, y = im_band()
        farbe = rnd.choice(farben)
        if rnd.random() < 0.35:
            r = rnd.uniform(1.6, 2.6)
            g.ellipse(((x - r) * S, (y - r) * S, (x + r) * S, (y + r) * S), fill=farbe)
        else:
            a = rnd.uniform(0, math.pi)
            lw, lh = rnd.uniform(2.5, 4.5), rnd.uniform(1.2, 2.0)
            pts = []
            for dx, dy in ((-lw, -lh), (lw, -lh), (lw, lh), (-lw, lh)):
                pts.append(((x + dx * math.cos(a) - dy * math.sin(a)) * S, (y + dx * math.sin(a) + dy * math.cos(a)) * S))
            g.polygon(pts, fill=farbe)

    # 3) Funkelsterne (vierzackig) entlang des Bandes
    def stern(x, y, r, farbe):
        d = r * 0.28
        pts = [(x, y - r), (x + d, y - d), (x + r, y), (x + d, y + d), (x, y + r), (x - d, y + d), (x - r, y), (x - d, y - d)]
        g.polygon([(px * S, py * S) for px, py in pts], fill=farbe)

    for x in range(70, w - 50, 96):
        stern(x, 5, 6, "#fff3b0")
        stern(w - x, h - 5, 6, "#ffffff")
    for y in range(60, h - 40, 96):
        stern(5, y, 6, "#ffffff")
        stern(w - 5, h - y, 6, "#fff3b0")

    # 4) Kleine Feuerwerke in den Ecken
    def feuerwerk(cx, cy, farbe, farbe2):
        for k in range(14):
            a = 2 * math.pi * k / 14
            l1, l2 = 9, 22 if k % 2 == 0 else 16
            g.line(((cx + math.cos(a) * l1) * S, (cy + math.sin(a) * l1) * S,
                    (cx + math.cos(a) * l2) * S, (cy + math.sin(a) * l2) * S), fill=farbe, width=int(2.0 * S))
            r = 2.3
            ex, ey = cx + math.cos(a) * (l2 + 3), cy + math.sin(a) * (l2 + 3)
            g.ellipse(((ex - r) * S, (ey - r) * S, (ex + r) * S, (ey + r) * S), fill=farbe2)
        g.ellipse(((cx - 4) * S, (cy - 4) * S, (cx + 4) * S, (cy + 4) * S), fill="#ffffff")

    feuerwerk(24, 24, "#ff4fa3", "#ffd24a")
    feuerwerk(w - 24, 24, "#35d0ff", "#ffffff")
    feuerwerk(24, h - 24, "#ffd24a", "#ff8a3d")
    feuerwerk(w - 24, h - 24, "#9b5cff", "#35d0ff")

    klein = ov.resize((w, h), Image.LANCZOS)
    card.paste(klein.convert("RGB"), (0, 0), klein.getchannel("A"))


def _rand_farbe() -> str:
    """Gibt den Farbcode des Rahmens zurück. Bei einem Tippfehler wird Blau genommen, damit nie etwas ausfällt."""
    wert = str(RAND_FARBE).strip().lower()
    wert = FARBEN.get(wert, wert)
    if len(wert) == 7 and wert.startswith("#"):
        try:
            int(wert[1:], 16)
            return wert
        except ValueError:
            pass
    return FARBEN["blau"]

# Kleines Schild "Black Friday Angebote" oben links auf der Karte (nach der Aktion auf False).
BLACK_FRIDAY_SCHILD = False
BLACK_FRIDAY_TEXT = "Black Friday Angebote"

# Logo als Wasserzeichen in der Mitte der Karte (Datei logo.png liegt neben bot.py).
LOGO_AKTIV = True
LOGO_GROESSE = 220      # Durchmesser in Pixeln (die Karte ist 340 Pixel hoch)
LOGO_DECKKRAFT = 0.25   # 0 = unsichtbar, 1 = voll sichtbar

# Suchbegriffe, gemischt aus vielen Bereichen. Du kannst sie frei ändern, löschen
# oder ergänzen. Der Bot mischt sie bei jedem Lauf neu durch.
KEYWORDS = [
    # Haushalt & Küche
    "Pfanne", "Küchenmesser", "Bettwäsche", "Staubsauger", "Kaffeemaschine","Matratze",
    "Vorratsdosen", "Handtücher", "Topfset", "Backform", "Brotbox",
    "Thermosflasche", "Wasserkocher", "Putzmittel", "Wäscheständer", "Kissen", "Möbel", "couch", "Regal",
    "Decke Kuschel", "Müllsäcke", "Mülleimer", "Aufbewahrungsbox", "waschpulver", "dr.oetker", "willowtree", 
    # Mode
    "Winterjacke", "Sneaker", "Jeans", "Pullover", "Socken", "flexfit", "k-swiss", 
    "Unterwäsche", "Rucksack", "Handtasche", "Mütze", "Schal", "Sportjacke", "Tanga", "Slip", "Strapsen", 
    "Gürtel", "Sonnenbrille", "Jugendkleidung", "baggyjeans", "Winterklamotten",
    # Beauty & Gesundheit
    "Parfum", "Jean Paul Gaultier", "Gesichtscreme", "Shampoo", "Rasierer", "Zahnbürste", "Deo",
    "Kosmetik", "Sport & Freizeit", "Wimperntusche", "eyeliner", "Lippenstift", "Puder", 
    "Yogamatte", "Hanteln", "Fahrradzubehör", "Trinkflasche Sport", "Leggings", "Pilates", 
    "HerrenLeggings", "Wanderschuhe", "gym", "Laufschuhe", "Fahrrad", 
    # Auto & Werkzeug
    "Autozubehör", "Reifen", "Felgen", "Werkzeugset", "Akkuschrauber", "Gartenschlauch", "Enteiser", 
    "Leiter", "Bohrer Set", "Winterreifen", "Allwetterreifen", "Tesla", "Teslazubehör", "Festool", "Makita", "Metabo", 
    # Spielzeug, Kinder & Haustier
    "Lego", "Puzzle", "Brettspiel", "Kuscheltier", "Babyspielzeug", "Pelikan", "Buntstifte", "Malkasten", 
    "Katzenspielzeug", "Kinderbuch", "Playmobil", "Barbie", "Babyzubehör", "Cindy", "Gesellschaftsspiele", 
    # Lebensmittel & Getränke
    "Kaffee Bohnen", "Tee", "Schokolade", "Nüsse", "Proteinriegel",
    "Olivenöl", "Gewürze", "Süßigkeiten", "chips", 
    # Technik 
    "Powerbank", "Playstation", "GTA6", "Bluetooth Lautsprecher", "LED Lampe", "Playstation", "TV", "Gadgets", "Home", "kitchengadgets", "Handwärmer", "vape", "elfbar", "e-zigarette", 
    # Kostüme
    "Halloween", "Fasching",
    # Angebote
    "Halloween", "Kostüme", "Makita", "Werkzeug", "Fiskars", "samsung", "Feuerwerk", "Böller", 
    # Alkohol
    "Gin", "Wein", "Whisky","Bier",
    # Weihnachten
    "Angebote", "Tannenbaum", "Kugeln", "Adventskalender", "Lametta", "Geschenke", "Weihnachtsspielzeug", "weihnachten", "Kinderspielzeug", 
    # Hobby
    "Angeln", "Fischen", "Angelruten", "Köder", "Darts", "Billiard", "Snowboard", "Bogenschießen", "Reiten", "Schwimmen", "Rally", "ski", 
    # Prime
    "Serien", 
    # Möbel
    "Furnier", "Holzbrett", "Schneidebrett", "Bastelholz", "Basteln", "Games", "GTA6", "Playstation", "Xbox", "Nintendo", "Konsole", 
    # Musikinstrumente
    "Violine", "Gitarre", "Akkordeon", "Keyboard", "Geige", "Flöte", "Mundharmonika", "Notenständer", 
]
MIN_DISCOUNT = 30          # nur Angebote mit mindestens so viel Prozent Rabatt
MIN_PRICE = 5.0            # Euro, darunter wird ignoriert
MAX_POSTS_PER_RUN = 12     # Ziel: so viele Posts pro Durchlauf (= pro Stunde)
MAX_SEARCHES_PER_RUN = 100  # Sicherung: so viele Amazon-Suchen höchstens pro Durchlauf
MAX_PAGES_PER_KEYWORD = 8  # so viele Ergebnisseiten (je 10 Treffer) pro Suchbegriff
PAGE_COOLDOWN_HOURS = 6    # Seiten ohne neue Deals werden so lange übersprungen
REPOST_AFTER_DAYS = 9      # gleiches Produkt frühestens nach so vielen Tagen
PAUSE_BETWEEN_SEARCHES = 3   # Sekunden (die Bibliothek bremst zusätzlich auf 1 Anfrage/Sek.)

# Uhrzeiten: Der Bot sendet nur in diesem Zeitfenster (volle Stunden, 24-Stunden-Format).
# Beispiel: 8 und 22 bedeutet von 08:00 bis 21:59 Uhr. Außerhalb passiert nichts.
# Mit "py bot.py --jetzt" kannst du das Zeitfenster einmalig überspringen.
ACTIVE_FROM_HOUR = 7
ACTIVE_UNTIL_HOUR = 22

# Doppelter Auslöser: GitHub startet den Bot zweimal pro Stunde. Läuft der erste Start,
# überspringt der zweite sich selbst. Fällt einer aus, springt der andere ein.
# So lange nach einem Lauf wird ein automatischer Start übersprungen (Minuten):
MIN_MINUTES_BETWEEN_RUNS = 50

STATE_FILE = Path(__file__).with_name("gepostet.json")
LOG_FILE = Path(__file__).with_name("bot.log")

DISCLOSURE = "Als Amazon-Partner verdiene ich an qualifizierten Verkäufen."
PRICE_NOTE = "Preis kann sich inzwischen geändert haben."
FOOTER = "⬇️ Deal an Freunde senden"


# ----------------------------------------------------------------------
# Hilfsfunktionen
# ----------------------------------------------------------------------
def scrub(text: str) -> str:
    """Ersetzt geheime Werte in Texten durch ***, damit sie nie in Protokollen auftauchen."""
    for name in ("TELEGRAM_TOKEN", "CREATORS_SECRET", "CREATORS_ID"):
        value = os.environ.get(name)
        if value:
            text = text.replace(value, "***")
    return text


def euro(value: float) -> str:
    return f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"


def get_resources():
    wanted = {
        "ITEM_INFO_DOT_TITLE",
        "IMAGES_DOT_PRIMARY_DOT_LARGE",
        "OFFERS_V2_DOT_LISTINGS_DOT_PRICE",
        "OFFERS_V2_DOT_LISTINGS_DOT_AVAILABILITY",
        "OFFERS_V2_DOT_LISTINGS_DOT_CONDITION",
        "OFFERS_V2_DOT_LISTINGS_DOT_IS_BUY_BOX_WINNER",
        "OFFERS_V2_DOT_LISTINGS_DOT_MERCHANT_INFO",
    }
    return [r for r in SearchItemsResource if r.name in wanted]


def link_for(item) -> str:
    """Kurzer Partner-Link: nur Produktnummer (ASIN) und deine Tracking-ID."""
    return f"https://www.amazon.de/dp/{item.asin}?tag={PARTNER_TAG}"


def parse_deal(item) -> dict | None:
    """Macht aus einem API-Item ein Deal-Dict, oder None wenn kein guter Deal."""
    try:
        listings = item.offers_v2.listings if item.offers_v2 else []
        if not listings:
            return None
        listing = next((l for l in listings if getattr(l, "is_buy_box_winner", False)), listings[0])
        price = listing.price
        if not price or not price.money:
            return None
        now = float(price.money.amount)
        if now < MIN_PRICE:
            return None

        percent = None
        old = None
        if price.savings and price.savings.percentage is not None:
            percent = float(price.savings.percentage)
        if price.saving_basis and price.saving_basis.money:
            old = float(price.saving_basis.money.amount)
        if percent is None and old and old > now:
            percent = round((old - now) / old * 100)
        if percent is None or percent < MIN_DISCOUNT:
            return None

        title = item.item_info.title.display_value
        image = None
        if item.images and item.images.primary and item.images.primary.large:
            image = item.images.primary.large.url

        return {
            "asin": item.asin,
            "title": title,
            "price": now,
            "old_price": old,
            "percent": int(round(percent)),
            "image": image,
            "link": link_for(item),
        }
    except (AttributeError, TypeError, ValueError):
        return None


def format_post(deal: dict) -> str:
    if deal["old_price"]:
        preis = f"🧨 Nur <b>{euro(deal['price'])}</b> statt {euro(deal['old_price'])}  (-{deal['percent']} %)"
    else:
        preis = f"🧨 Nur <b>{euro(deal['price'])}</b>  (-{deal['percent']} %)"
    lines = [preis, "", f"👉 {deal['link']}", "", FOOTER]
    return "\n".join(lines)


# ----------------------------------------------------------------------
# Karte (flaches Bild: Foto links, Preis rechts)
# ----------------------------------------------------------------------
CARD_W, CARD_H = 1000, 340


def format_caption(deal: dict) -> str:
    """Text unter der Karte: nur Link und Fußzeile."""
    return "\n".join([f"👉 {deal['link']}", "", FOOTER])


def _font(size: int, bold: bool = False):
    names = (
        ["DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "NotoSans-Bold.ttf", "arialbd.ttf"]
        if bold
        else ["DejaVuSans.ttf", "LiberationSans-Regular.ttf", "NotoSans-Regular.ttf", "arial.ttf"]
    )
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _fit(text: str, font, max_w: float) -> str:
    """Kürzt einen Text mit ... so, dass er in die Breite passt."""
    if font.getlength(text) <= max_w:
        return text
    while text and font.getlength(text + "…") > max_w:
        text = text[:-1]
    return text.rstrip() + "…"


def _wrap(text: str, font, max_w: float, max_lines: int) -> list[str]:
    lines: list[str] = []
    cur = ""
    for word in text.split():
        test = f"{cur} {word}".strip()
        if font.getlength(test) <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = _fit(lines[-1] + "…", font, max_w)
    return [_fit(line, font, max_w) for line in lines]


_LOGO_CACHE: dict = {}


def _logo():
    """Lädt logo.png einmal und macht es durchsichtig. Gibt None zurück, wenn es fehlt."""
    if "logo" not in _LOGO_CACHE:
        logo = None
        try:
            if LOGO_AKTIV and Image is not None:
                src = Image.open(Path(__file__).with_name("logo.png")).convert("RGBA")
                src = src.resize((LOGO_GROESSE, LOGO_GROESSE), Image.LANCZOS)
                alpha = src.getchannel("A").point(lambda a: int(a * LOGO_DECKKRAFT))
                src.putalpha(alpha)
                logo = src
        except Exception as exc:  # fehlendes Logo darf nie den Lauf stoppen
            print(f"[Hinweis] Logo nicht geladen: {scrub(str(exc))}")
        _LOGO_CACHE["logo"] = logo
    return _LOGO_CACHE["logo"]


def make_card(deal: dict) -> bytes | None:
    """Baut die Karte als JPEG. Gibt None zurück, wenn etwas nicht klappt (dann gibt es den klassischen Post)."""
    if Image is None or not deal.get("image"):
        return None
    try:
        resp = requests.get(deal["image"], timeout=20)
        resp.raise_for_status()
        photo = Image.open(io.BytesIO(resp.content)).convert("RGBA")

        card = Image.new("RGB", (CARD_W, CARD_H), "white")
        box = CARD_H - 40
        photo.thumbnail((box, box))
        flat = Image.new("RGBA", photo.size, "white")
        flat.alpha_composite(photo)
        card.paste(flat.convert("RGB"), (20 + (box - photo.width) // 2, 20 + (box - photo.height) // 2))

        logo = _logo()
        if logo is not None:  # Wasserzeichen unter dem Text, Preis und Titel bleiben gut lesbar
            card.paste(logo.convert("RGB"), ((CARD_W - logo.width) // 2, (CARD_H - logo.height) // 2), logo.getchannel("A"))

        d = ImageDraw.Draw(card)

        if BLACK_FRIDAY_SCHILD:
            f_bf = _font(19, True)
            bw = int(f_bf.getlength(BLACK_FRIDAY_TEXT)) + 26
            d.rounded_rectangle((26, 26, 26 + bw, 26 + 34), radius=10, fill="#0b3d2e")
            d.text((26 + bw / 2, 26 + 17), BLACK_FRIDAY_TEXT, font=f_bf, fill="white", anchor="mm")
        x = CARD_H + 10
        right = CARD_W - 30

        # Titel (höchstens 2 Zeilen)
        f_title = _font(30)
        y = 26
        for line in _wrap(deal["title"], f_title, right - x, 2):
            d.text((x, y), line, font=f_title, fill="#222222")
            y += 40

        # Rabatt-Schild rechts
        badge_text = f"-{deal['percent']} %"
        f_badge = _font(46, True)
        bw = int(f_badge.getlength(badge_text)) + 44
        bx0, by0, by1 = right - bw, 140, 226
        d.rounded_rectangle((bx0, by0, right, by1), radius=16, fill="#e53935")
        d.text((bx0 + bw / 2, (by0 + by1) / 2), badge_text, font=f_badge, fill="white", anchor="mm")

        # Preis (wird kleiner, wenn er nicht passt)
        price_text = euro(deal["price"])
        size = 80
        f_price = _font(size, True)
        while f_price.getlength(price_text) > bx0 - x - 20 and size > 40:
            size -= 4
            f_price = _font(size, True)
        d.text((x, (by0 + by1) / 2), price_text, font=f_price, fill="#1a8f3c", anchor="lm")

        # alter Preis, durchgestrichen
        if deal["old_price"]:
            old_text = f"statt {euro(deal['old_price'])}"
            f_old = _font(32)
            oy = 252
            d.text((x, oy), old_text, font=f_old, fill="#777777")
            mid = oy + 22
            d.line((x, mid, x + f_old.getlength(old_text), mid), fill="#777777", width=2)

        if BLACK_FRIDAY_RAND:
            if str(RAND_FARBE).strip().lower() in ("regenbogen", "rainbow"):
                _regenbogen_rand(card)
            elif str(RAND_FARBE).strip().lower() in ("weihnachten", "weihnacht", "christmas"):
                _weihnachts_rand(card)
            elif str(RAND_FARBE).strip().lower() in ("silvester", "neujahr", "newyear"):
                _silvester_rand(card)
            elif str(RAND_FARBE).strip().lower() in ("weihnachten2", "weihnachten-duenn", "christmas2"):
                _weihnachts_rand(card, duenn=True)
            else:
                d.rectangle((0, 0, CARD_W - 1, CARD_H - 1), outline=_rand_farbe(), width=14)
        else:
            d.rectangle((0, 0, CARD_W - 1, CARD_H - 1), outline="#dddddd", width=2)
        out = io.BytesIO()
        card.save(out, "JPEG", quality=90)
        return out.getvalue()
    except Exception as exc:  # die Karte darf nie den Lauf stoppen
        print(f"[Hinweis] Karte für {deal.get('asin')} nicht möglich: {scrub(str(exc))}")
        return None


# ----------------------------------------------------------------------
# Doppelpost-Schutz
# ----------------------------------------------------------------------
def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def already_posted(state: dict, deal: dict) -> bool:
    entry = state.get(deal["asin"])
    if not entry:
        return False
    posted_at = datetime.fromisoformat(entry["time"])
    if datetime.now() - posted_at > timedelta(days=REPOST_AFTER_DAYS):
        return False
    # Nur erneut posten, wenn der Preis seit dem letzten Post deutlich gefallen ist
    return deal["price"] >= entry["price"] * 0.95


# ----------------------------------------------------------------------
# Telegram
# ----------------------------------------------------------------------
def _telegram_post(url: str, data: dict, files: dict | None = None) -> requests.Response:
    r = requests.post(url, data=data, files=files, timeout=60)
    if r.status_code == 429:  # Telegram bremst: kurz warten und einmal wiederholen
        wait = 5
        try:
            wait = int(r.json().get("parameters", {}).get("retry_after", 5))
        except (ValueError, TypeError, AttributeError):
            pass
        time.sleep(min(wait, 60) + 1)
        r = requests.post(url, data=data, files=files, timeout=60)
    return r


def send_telegram(deal: dict, text: str) -> None:
    token = os.environ["TELEGRAM_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    base = f"https://api.telegram.org/bot{token}"
    if POST_STYLE == "karte":
        card = make_card(deal)
        if card:
            r = _telegram_post(
                f"{base}/sendPhoto",
                {"chat_id": chat_id, "caption": format_caption(deal), "parse_mode": "HTML"},
                files={"photo": ("deal.jpg", card, "image/jpeg")},
            )
            if r.ok:
                return
            print(f"[Hinweis] Karte für {deal['asin']} abgelehnt, sende klassischen Post.")
    # klassischer Post (auch Rückfall, falls die Karte nicht klappt)
    if deal["image"] and len(text) <= 1024:
        r = _telegram_post(
            f"{base}/sendPhoto",
            {"chat_id": chat_id, "photo": deal["image"], "caption": text, "parse_mode": "HTML"},
        )
        if r.ok:
            return
    r = _telegram_post(
        f"{base}/sendMessage",
        {"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
    )
    r.raise_for_status()


# ----------------------------------------------------------------------
# Hauptablauf
# ----------------------------------------------------------------------
def collect_deals(api: AmazonCreatorsApi, state: dict) -> tuple[list[dict], dict]:
    """Sucht so lange, bis genug neue Deals da sind (oder das Such-Limit erreicht ist).

    Es werden erst Seite 1 aller Suchbegriffe durchsucht, dann Seite 2 usw. So kommen
    viele Bereiche vor, und tiefere Seiten nur, wenn sie wirklich gebraucht werden.
    """
    resources = get_resources()
    now = datetime.now()
    # Seiten, die zuletzt keine neuen Deals hatten, eine Weile überspringen (spart Anfragen)
    cooldown = {
        key: ts
        for key, ts in state.get("_seiten", {}).items()
        if now - datetime.fromisoformat(ts) < timedelta(hours=PAGE_COOLDOWN_HOURS)
    }
    state["_seiten"] = cooldown

    active = random.sample(KEYWORDS, len(KEYWORDS))
    seen: set[str] = set()
    groups: dict[str, list[dict]] = {}
    stats = {"searches": 0, "errors": 0, "skipped": 0, "aborted": False}
    new_count = 0
    errors_in_row = 0

    def finished() -> bool:
        return (
            new_count >= MAX_POSTS_PER_RUN
            or stats["searches"] >= MAX_SEARCHES_PER_RUN
            or errors_in_row >= 5
        )

    for page in range(1, MAX_PAGES_PER_KEYWORD + 1):
        for keyword in list(active):
            if finished():
                break
            key = f"{keyword}|{page}"
            if key in cooldown:
                stats["skipped"] += 1
                continue
            stats["searches"] += 1
            try:
                result = api.search_items(
                    keywords=keyword,
                    item_count=10,
                    item_page=page,
                    min_saving_percent=MIN_DISCOUNT,
                    resources=resources or None,
                )
                errors_in_row = 0
            except Exception as exc:  # einzelne Fehler sollen den Lauf nicht stoppen
                stats["errors"] += 1
                errors_in_row += 1
                print(f"[Warnung] Suche '{keyword}' Seite {page} fehlgeschlagen: {scrub(str(exc))}")
                time.sleep(PAUSE_BETWEEN_SEARCHES)
                continue
            items = result.items or []
            if not items:
                active.remove(keyword)  # keine weiteren Seiten für diesen Begriff
            found = 0
            for item in items:
                deal = parse_deal(item)
                if deal and deal["asin"] not in seen and not already_posted(state, deal):
                    seen.add(deal["asin"])
                    deal["keyword"] = keyword
                    groups.setdefault(keyword, []).append(deal)
                    found += 1
            if found == 0:
                cooldown[key] = now.isoformat()
            new_count += found
            print(f"  Suche {stats['searches']}: {keyword} (Seite {page}): {found} neue Deals")
            time.sleep(PAUSE_BETWEEN_SEARCHES)
        if finished():
            break

    if errors_in_row >= 5:
        stats["aborted"] = True
        print("[Abbruch] 5 Fehler in Folge. Mögliche Ursache: Amazon-Limit oder Zugang gesperrt.")

    # Abwechselnd aus jedem Bereich den besten Deal nehmen (Rundlauf)
    per_keyword = list(groups.values())
    for group in per_keyword:
        group.sort(key=lambda d: d["percent"], reverse=True)
    random.shuffle(per_keyword)
    mixed: list[dict] = []
    while any(per_keyword):
        for group in per_keyword:
            if group:
                mixed.append(group.pop(0))
    return mixed, stats


def in_active_hours(now: datetime | None = None) -> bool:
    hour = (now or datetime.now()).hour
    return ACTIVE_FROM_HOUR <= hour < ACTIVE_UNTIL_HOUR


def write_log(text: str) -> None:
    """Schreibt eine Zeile in bot.log, damit du später nachsehen kannst, was der Bot getan hat."""
    try:
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%d.%m.%Y %H:%M}  {text}\n")
    except OSError:
        pass


def main() -> None:
    dry_run = "--dry-run" in sys.argv
    if "--jetzt" not in sys.argv and not dry_run and not in_active_hours():
        print(f"Außerhalb des Zeitfensters ({ACTIVE_FROM_HOUR}:00 bis {ACTIVE_UNTIL_HOUR}:00 Uhr). Nichts gesendet.")
        return
    state = load_state()
    if "--jetzt" not in sys.argv and not dry_run:
        last = state.get("_letzter_lauf")
        if last:
            try:
                age = datetime.now() - datetime.fromisoformat(last)
            except ValueError:
                age = None
            if age is not None and age < timedelta(minutes=MIN_MINUTES_BETWEEN_RUNS):
                minutes = int(age.total_seconds() // 60)
                print(f"Letzter Lauf war vor {minutes} Minuten (Pause: {MIN_MINUTES_BETWEEN_RUNS}). Übersprungen.")
                return
    api = AmazonCreatorsApi(
        credential_id=os.environ["CREATORS_ID"],
        credential_secret=os.environ["CREATORS_SECRET"],
        version=os.environ["CREATORS_VERSION"],
        tag=PARTNER_TAG,
        country=Country.DE,
        throttling=1,
    )
    deals, stats = collect_deals(api, state)
    if not dry_run:
        save_state(state)  # merkt sich auch, welche Seiten leer waren
    print(
        f"{len(deals)} neue Deals gefunden "
        f"({stats['searches']} Suchen, {stats['errors']} Fehler, {stats['skipped']} Seiten übersprungen)."
    )

    sent = 0
    for deal in deals[:MAX_POSTS_PER_RUN]:
        text = format_post(deal)
        if dry_run:
            print("-" * 40)
            if POST_STYLE == "karte":
                print(f"[Karte] {deal['title'][:60]} | {euro(deal['price'])} (-{deal['percent']} %)")
                print(format_caption(deal))
            else:
                print(text)
            continue
        try:
            send_telegram(deal, text)
        except Exception as exc:
            print(f"[Fehler] Telegram-Versand für {deal['asin']} fehlgeschlagen: {scrub(str(exc))}")
            continue
        state[deal["asin"]] = {"time": datetime.now().isoformat(), "price": deal["price"]}
        save_state(state)
        sent += 1
        time.sleep(1)

    if not dry_run:
        write_log(
            f"gesendet: {sent} von {MAX_POSTS_PER_RUN} | gefunden: {len(deals)} | "
            f"Suchen: {stats['searches']} | Fehler: {stats['errors']}"
            + (" | ABGEBROCHEN" if stats["aborted"] else "")
        )
        if not stats["aborted"]:
            state["_letzter_lauf"] = datetime.now().isoformat()
            save_state(state)
    print(f"Fertig. {sent if not dry_run else 0} Posts gesendet.")


if __name__ == "__main__":
    main()
