import os
import re
import json
import time
import calendar
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import feedparser
import requests
from google import genai

HOURS_BACK = 18
MAX_ARTICLES_PER_FEED = 6
TELEGRAM_MAX_LEN = 4000
HISTORY_FILE = "history.json"
MAX_HISTORY_REPORTS = 3
MAX_SEEN_URLS = 600

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; MorningBriefingBot/1.0)"
}

GN = "htt" + "ps://news.google.com/rss/search?q=site:"

FEEDS = {
    "POLSKA (Polityka, Gospodarka, Analizy)": [
        "https://www.osw.waw.pl/pl/rss.xml",
        "https://www.pism.pl/rss",
        "https://www.rp.pl/rss_main",
        GN + "gazetaprawna.pl&hl=pl&gl=PL&ceid=PL:pl",
        "https://defence24.pl/rss",
        "https://www.bankier.pl/rss/wiadomosci.xml",
    ],
    "EUROPA I WSCHÓD": [
        GN + "politico.eu&hl=en-US&gl=US&ceid=US:en",
        GN + "kyivindependent.com&hl=en-US&gl=US&ceid=US:en",
        "https://www.france24.com/en/europe/rss",
        "https://rss.dw.com/rdf/rss-en-world",
    ],
    "ŚWIAT I GEOPOLITYKA GLOBALNA": [
        "https://feeds.bbci.co.uk/news/world/rss.xml",
        "https://www.aljazeera.com/xml/rss/all.xml",
        "https://foreignpolicy.com/feed/",
        "https://rss.nytimes.com/services/xml/rss/nyt/World.xml",
    ],
    "AZJA I INDO-PACYFIK": [
        "https://www.scmp.com/rss/91/feed",
        "https://thediplomat.com/feed/",
        "https://www3.nhk.or.jp/rss/news/cat0.xml",
    ],
}


def load_history() -> dict:
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return {
                    "seen_urls": data.get("seen_urls", []),
                    "recent_reports": data.get("recent_reports", []),
                }
        except Exception as e:
            print(f"[INFO] Nie udało się wczytać historii ({e}), tworzę nową.")
    return {"seen_urls": [], "recent_reports": []}


def save_history(history: dict, new_urls: list[str], report_text: str, timestamp_str: str):
    seen = list(dict.fromkeys(history["seen_urls"] + new_urls))[-MAX_SEEN_URLS:]
    reports = history["recent_reports"] + [
        {"timestamp": timestamp_str, "text": report_text}
    ]
    reports = reports[-MAX_HISTORY_REPORTS:]

    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(
            {"seen_urls": seen, "recent_reports": reports},
            f,
            ensure_ascii=False,
            indent=2,
        )


def clean_html(raw_text: str) -> str:
    return re.sub(r"<[^>]+>", "", raw_text or "").strip()


def is_recent(entry, cutoff_utc: datetime) -> bool:
    time_struct = entry.get("published_parsed") or entry.get("updated_parsed")
    if not time_struct:
        return True
    pub_dt = datetime.fromtimestamp(calendar.timegm(time_struct), tz=timezone.utc)
    return pub_dt >= cutoff_utc


def fetch_news(seen_urls: set[str]) -> tuple[str, list[str]]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=HOURS_BACK)
    sections = []
    fetched_urls = []

    for region, urls in FEEDS.items():
        region_articles = []
        for url in urls:
            try:
                resp = requests.get(url, headers=HEADERS, timeout=10)
                resp.raise_for_status()
                feed = feedparser.parse(resp.content)

                count = 0
                for entry in feed.entries:
                    if count >= MAX_ARTICLES_PER_FEED:
                        break
                    if not is_recent(entry, cutoff):
                        continue

                    link = entry.get("link", "").strip()
                    if not link or link in seen_urls:
                        continue

                    title = clean_html(entry.get("title", "Brak tytułu"))
                    summary = clean_html(entry.get("summary", ""))[:220]

                    region_articles.append(
                        f"- Tytuł: {title}\n  Opis: {summary}\n  Link: {link}"
                    )
                    fetched_urls.append(link)
                    count += 1
            except Exception as e:
                print(f"[BŁĄD RSS] {url}: {e}")

        if region_articles:
            sections.append(f"=== {region} ===\n" + "\n".join(region_articles))

    return "\n\n".join(sections), fetched_urls


def summarize_news(raw_news: str, recent_reports: list[dict], now_pl: datetime) -> str:
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    edition = "☀️ PORANNY RAPORT" if now_pl.hour < 14 else "🌆 WIECZORNY RAPORT"
    date_str = now_pl.strftime("%d.%m.%Y, %H:%M")

    if recent_reports:
        history_block = "\n\n---\n\n".join(
            f"[{r['timestamp']}]\n{r['text']}" for r in recent_reports
        )
    else:
        history_block = "Brak wcześniejszych raportów."

    prompt = f"""
    Jesteś głównym analitykiem geopolitycznym. Przygotuj po polsku raport:
    <b>{edition} ({date_str})</b>

    ZASADY KRYTYCZNE (PAMIĘĆ I AKTUALIZACJE):
    1. Poniżej masz POPRZEDNIE RAPORTY, które użytkownik już przeczytał.
    2. ZAKAZ DUBLI: Jeśli w NOWYCH DANYCH pojawia się temat opisany już w poprzednich raportach i nie wnosi żadnych istotnych nowych faktów — CAŁKOWICIE GO POMIŃ.
    3. AKTUALIZACJE (🔄): Jeśli nowe artykuły wnoszą ważny rozwój wydarzeń do wcześniejszego tematu (np. oficjalna reakcja, decyzja, eskalacja, nowe liczby) — uwzględnij go, zacznij nagłówek od „🔄 [AKTUALIZACJA]” i napisz krótko, co dokładnie nowego się wydarzyło względem poprzedniego raportu.
    4. Podziel raport na sekcje (pomiń sekcję, jeśli nie ma w niej nic nowego):
       <b>🇵🇱 POLSKA</b>
       <b>🇪🇺 EUROPA I WSCHÓD</b>
       <b>🌍 ŚWIAT I GEOPOLITYKA</b>
       <b>🌏 AZJA I PACYFIK</b>
    5. Usuń duplikaty między mediami i wybierz maksymalnie 10–12 najważniejszych, świeżych punktów.
    6. Każdy punkt to: pogrubiony krótki nagłówek, 1–2 konkretne zdania sedna oraz link HTML: <a href="URL">Źródło</a>.
    7. Używaj WYŁĄCZNIE linków z NOWYCH DANYCH. Nie wymyślaj URL-i.
    8. FORMATOWANIE: Używaj TYLKO tagów HTML obsługiwanych przez Telegram: <b>, <i>, <a href="...">.
       ZABRONIONE są tagi <p>, <br>, <ul>, <li>, <h1> oraz znaczniki Markdown (**, ##, ```).
       Zawsze domykaj każdy otwarty tag HTML.

    POPRZEDNIE RAPORTY (JUŻ WYSŁANE):
    {history_block}

    NOWE DANE ŹRÓDŁOWE:
    {raw_news}
    """

    for attempt in range(3):
        try:
            response = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=prompt,
            )
            break
        except Exception:
            if attempt == 2:
                raise
            print(f"Serwer AI zajęty, ponawiam za 10s... (próba {attempt + 1}/3)")
            time.sleep(10)

    text = response.text.strip()
    text = re.sub(r"^```html\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
    return text


def split_message(text: str, max_len: int = TELEGRAM_MAX_LEN) -> list[str]:
    if len(text) <= max_len:
        return [text]

    chunks = []
    current_chunk = ""

    for paragraph in text.split("\n\n"):
        if len(current_chunk) + len(paragraph) + 2 > max_len:
            if current_chunk:
                chunks.append(current_chunk.strip())
                current_chunk = ""

            if len(paragraph) > max_len:
                for line in paragraph.split("\n"):
                    if len(current_chunk) + len(line) + 1 > max_len:
                        chunks.append(current_chunk.strip())
                        current_chunk = line + "\n"
                    else:
                        current_chunk += line + "\n"
            else:
                current_chunk = paragraph + "\n\n"
        else:
            current_chunk += paragraph + "\n\n"

    if current_chunk.strip():
        chunks.append(current_chunk.strip())

    return chunks


def send_telegram(text: str):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    url = "htt" + "ps://" + f"api.telegram.org/bot{token}/sendMessage"

    chunks = split_message(text)
    for i, chunk in enumerate(chunks, start=1):
        payload = {
            "chat_id": chat_id,
            "text": chunk,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        resp = requests.post(url, json=payload, timeout=15)
        if not resp.ok and "parse entities" in resp.text:
            print(f"[INFO] Błędny HTML w części {i}, wysyłam jako czysty tekst...")
            plain = re.sub(r'<a href="([^"]+)">([^<]+)</a>', r'\2 (\1)', chunk)
            plain = re.sub(r"<[^>]+>", "", plain)
            payload.pop("parse_mode", None)
            payload["text"] = plain
            resp = requests.post(url, json=payload, timeout=15)
        if not resp.ok:
            print(f"[BŁĄD TELEGRAMA część {i}]: {resp.text}")
            resp.raise_for_status()
        time.sleep(0.5)


if __name__ == "__main__":
    now_pl = datetime.now(ZoneInfo("Europe/Warsaw"))

    if os.environ.get("CHECK_WARSAW_HOUR") == "1":
        if now_pl.hour not in (10, 18):
            print(f"Aktualna godzina w Polsce: {now_pl.strftime('%H:%M')} — pomijam (cel: 10:00 lub 18:00).")
            raise SystemExit(0)

    history = load_history()
    seen_set = set(history["seen_urls"])

    print("Pobieranie nowych artykułów...")
    raw_news, new_urls = fetch_news(seen_set)

    if not raw_news.strip():
        print("Brak nowych artykułów od ostatniego raportu.")
    else:
        print(f"Znaleziono {len(new_urls)} nowych artykułów. Generuję raport...")
        briefing = summarize_news(raw_news, history["recent_reports"], now_pl)
        print("Wysyłanie na Telegram...")
        send_telegram(briefing)
        save_history(history, new_urls, briefing, now_pl.strftime("%d.%m.%Y %H:%M"))
        print("Gotowe! Pamięć raportów zaktualizowana.")
