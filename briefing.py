import os
import re
import time
import calendar
from datetime import datetime, timedelta, timezone
import feedparser
import requests
from google import genai

HOURS_BACK = 24
MAX_ARTICLES_PER_FEED = 5
TELEGRAM_MAX_LEN = 4000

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


def clean_html(raw_text: str) -> str:
    return re.sub(r"<[^>]+>", "", raw_text or "").strip()


def is_recent(entry, cutoff_utc: datetime) -> bool:
    time_struct = entry.get("published_parsed") or entry.get("updated_parsed")
    if not time_struct:
        return True
    pub_dt = datetime.fromtimestamp(calendar.timegm(time_struct), tz=timezone.utc)
    return pub_dt >= cutoff_utc


def fetch_news() -> str:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=HOURS_BACK)
    sections = []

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

                    title = clean_html(entry.get("title", "Brak tytułu"))
                    summary = clean_html(entry.get("summary", ""))[:220]
                    link = entry.get("link", "")

                    if link:
                        region_articles.append(
                            f"- Tytuł: {title}\n  Opis: {summary}\n  Link: {link}"
                        )
                        count += 1
            except Exception as e:
                print(f"[BŁĄD RSS] {url}: {e}")

        if region_articles:
            sections.append(f"=== {region} ===\n" + "\n".join(region_articles))

    return "\n\n".join(sections)


def summarize_news(raw_news: str) -> str:
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    today_str = datetime.now().strftime("%d.%m.%Y")

    prompt = f"""
    Jesteś głównym analitykiem geopolitycznym. Przygotuj poranny raport z dnia {today_str} po polsku.

    ZASADY KRYTYCZNE:
    1. Podziel raport na sekcje:
       <b>🇵🇱 POLSKA</b>
       <b>🇪🇺 EUROPA I WSCHÓD</b>
       <b>🌍 ŚWIAT I GEOPOLITYKA</b>
       <b>🌏 AZJA I PACYFIK</b>
    2. Usuń duplikaty (jeśli 3 źródła piszą o tym samym, połącz to w jeden punkt).
    3. Wybierz łącznie maksymalnie 12 najważniejszych wydarzeń (po 2-4 na sekcję).
    4. Każdy punkt to: pogrubiony krótki nagłówek, 1-2 konkretne zdania sedna oraz link w formacie HTML: <a href="URL">Źródło</a>.
    5. Używaj WYŁĄCZNIE linków podanych poniżej. Nie wymyślaj żadnych adresów URL.
    6. FORMATOWANIE: Używaj TYLKO tagów HTML obsługiwanych przez Telegram: <b>, <i>, <a href="...">.
       ZABRONIONE są tagi <p>, <br>, <ul>, <li>, <h1> oraz znaczniki Markdown (**, ##, ```).
       Zawsze domykaj każdy otwarty tag HTML.

    DANE ŹRÓDŁOWE:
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
            print(f"Serwer AI chwilowo zajęty, ponawiam za 10s... (próba {attempt + 1}/3)")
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
    print("Pobieranie newsów z ostatnich 24h...")
    raw_news = fetch_news()

    if not raw_news.strip():
        print("Brak nowych artykułów.")
    else:
        print("Generowanie raportu przez AI...")
        briefing = summarize_news(raw_news)
        print("Wysyłanie na Telegram...")
        send_telegram(briefing)
        print("Gotowe!")
