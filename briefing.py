import os
import re
import json
import html
import time
import calendar
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import feedparser
import requests
from google import genai
from google.genai import types

HOURS_BACK = 18
MAX_ARTICLES_PER_FEED = 15
TELEGRAM_MAX_LEN = 3900
HISTORY_FILE = "history.json"
MAX_HISTORY_REPORTS = 3
MAX_SEEN_URLS = 8000

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; MorningBriefingBot/3.0)"
}

GN = "htt" + "ps://news.google.com/rss/search?q=site:"
GN_SEARCH = "htt" + "ps://news.google.com/rss/search?q="

BATCH_1_FEEDS = {
    "🇵🇱 POLSKA": [
        "https://www.osw.waw.pl/pl/rss.xml",
        "https://www.pism.pl/rss",
        "https://www.rp.pl/rss_main",
        "https://defence24.pl/rss",
        "https://www.bankier.pl/rss/wiadomosci.xml",
        GN + "pap.pl&hl=pl&gl=PL&ceid=PL:pl",
        GN + "gazetaprawna.pl&hl=pl&gl=PL&ceid=PL:pl",
        GN + "pb.pl&hl=pl&gl=PL&ceid=PL:pl",
        GN + "energetyka24.com&hl=pl&gl=PL&ceid=PL:pl",
    ],
    "🇪🇺 EUROPA I WSCHÓD": [
        GN + "politico.eu&hl=en-US&gl=US&ceid=US:en",
        GN + "kyivindependent.com&hl=en-US&gl=US&ceid=US:en",
        "https://www.france24.com/en/europe/rss",
        "https://rss.dw.com/rdf/rss-en-world",
        "https://www.euronews.com/rss",
        "https://www.theguardian.com/world/europe-news/rss",
        "https://meduza.io/rss/en/all",
        GN + "balkaninsight.com&hl=en-US&gl=US&ceid=US:en",
        GN + "eurasianet.org&hl=en-US&gl=US&ceid=US:en",
        GN + "err.ee+OR+site:lrt.lt&hl=en-US&gl=US&ceid=US:en",
    ],
    "🌎 AMERYKI": [
        "https://rss.nytimes.com/services/xml/rss/nyt/World.xml",
        GN + "reuters.com&hl=en-US&gl=US&ceid=US:en",
        GN + "apnews.com&hl=en-US&gl=US&ceid=US:en",
        "https://www.theguardian.com/world/americas/rss",
        "https://foreignpolicy.com/feed/",
        "https://en.mercopress.com/rss/",
        "https://www.cbc.ca/webfeed/rss/rss-world",
        GN + "americasquarterly.org+OR+site:brazilian.report&hl=en-US&gl=US&ceid=US:en",
        GN + "batimes.com.ar+OR+site:mexiconewsdaily.com&hl=en-US&gl=US&ceid=US:en",
    ],
    "🌍 BLISKI WSCHÓD I AFRYKA": [
        "https://www.aljazeera.com/xml/rss/all.xml",
        "https://feeds.bbci.co.uk/news/world/rss.xml",
        "https://www.timesofisrael.com/feed/",
        "https://www.middleeasteye.net/rss",
        "https://www.theguardian.com/world/africa/rss",
        "https://www.africanews.com/feed/rss",
        GN + "theafricareport.com&hl=en-US&gl=US&ceid=US:en",
        GN + "dailymaverick.co.za&hl=en-US&gl=US&ceid=US:en",
        GN + "theeastafrican.co.ke+OR+site:premiumtimesng.com&hl=en-US&gl=US&ceid=US:en",
        GN + "al-monitor.com+OR+site:arabnews.com&hl=en-US&gl=US&ceid=US:en",
    ],
    "🌏 AZJA I INDO-PACYFIK": [
        "https://www.scmp.com/rss/91/feed",
        "https://thediplomat.com/feed/",
        "https://www3.nhk.or.jp/rss/news/cat0.xml",
        GN + "asia.nikkei.com&hl=en-US&gl=US&ceid=US:en",
        "https://www.thehindu.com/news/international/feeder/default.rss",
        "https://indianexpress.com/section/india/feed/",
        GN + "livemint.com+OR+site:economictimes.indiatimes.com&hl=en-US&gl=US&ceid=US:en",
        "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml&category=6511",
        GN + "straitstimes.com+OR+site:bangkokpost.com+OR+site:thejakartapost.com&hl=en-US&gl=US&ceid=US:en",
        GN + "en.yna.co.kr+OR+site:koreaherald.com&hl=en-US&gl=US&ceid=US:en",
        "https://www.abc.net.au/news/feed/2942460/rss.xml",
    ],
}

BATCH_2_FEEDS = {
    "🤖 SZTUCZNA INTELIGENCJA (AI)": [
        "https://techcrunch.com/category/artificial-intelligence/feed/",
        "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
        "https://www.technologyreview.com/topic/artificial-intelligence/feed",
        "https://venturebeat.com/category/ai/feed/",
        "https://the-decoder.com/feed/",
        "https://blog.google/technology/ai/rss/",
        "https://huggingface.co/blog/feed.xml",
        GN + "openai.com+OR+site:anthropic.com&hl=en-US&gl=US&ceid=US:en",
        GN_SEARCH + "artificial+intelligence+OR+OpenAI+OR+Anthropic+OR+Gemini+OR+LLM+OR+Nvidia+AI&hl=en-US&gl=US&ceid=US:en",
        GN_SEARCH + "sztuczna+inteligencja+OR+modele+AI&hl=pl&gl=PL&ceid=PL:pl",
    ],
    "📊 RYNKI I MAKROEKONOMIA": [
        GN + "ft.com&hl=en-US&gl=US&ceid=US:en",
        GN + "bloomberg.com&hl=en-US&gl=US&ceid=US:en",
        GN + "reuters.com+markets+OR+central+bank+OR+inflation&hl=en-US&gl=US&ceid=US:en",
        GN + "cnbc.com+markets+OR+economy&hl=en-US&gl=US&ceid=US:en",
        "https://oilprice.com/rss/main",
    ],
    "🪙 KRYPTO I FINANSE CYFROWE": [
        "https://www.coindesk.com/arc/outboundfeeds/rss/",
        GN + "theblock.co&hl=en-US&gl=US&ceid=US:en",
        "https://cointelegraph.com/rss",
        GN + "dlnews.com&hl=en-US&gl=US&ceid=US:en",
    ],
    "🛡️ CYBERBEZPIECZEŃSTWO, OBRONNOŚĆ I KOSMOS": [
        "https://therecord.media/feed",
        "https://www.bleepingcomputer.com/feed/",
        "https://feeds.feedburner.com/TheHackersNews",
        "https://krebsonsecurity.com/feed/",
        "https://www.darkreading.com/rss.xml",
        "https://sekurak.pl/feed/",
        "https://spacenews.com/feed/",
        "https://arstechnica.com/space/feed/",
        "https://breakingdefense.com/feed/",
        "https://warontherocks.com/feed/",
        GN + "defensenews.com+OR+site:janes.com&hl=en-US&gl=US&ceid=US:en",
        GN_SEARCH + "China+space+OR+ESA+OR+ISRO+OR+JAXA+satellite+OR+rocket&hl=en-US&gl=US&ceid=US:en",
    ],
    "⚙️ ROBOTYKA, PÓŁPRZEWODNIKI I ENERGIA": [
        "https://spectrum.ieee.org/feeds/feed.rss",
        "https://www.therobotreport.com/feed/",
        "https://techxplore.com/rss-feed/robotics-news/",
        "https://semiengineering.com/feed/",
        "https://www.canarymedia.com/rss.rss",
        "https://www.pv-magazine.com/feed/",
        GN + "digitimes.com+OR+site:trendforce.com&hl=en-US&gl=US&ceid=US:en",
        GN + "semianalysis.com+OR+site:eetimes.com&hl=en-US&gl=US&ceid=US:en",
        GN + "world-nuclear-news.org&hl=en-US&gl=US&ceid=US:en",
        GN_SEARCH + "humanoid+robot+OR+Unitree+OR+Figure+AI+OR+Boston+Dynamics+OR+solid-state+battery+OR+nuclear+fusion&hl=en-US&gl=US&ceid=US:en",
    ],
    "🧬 NAUKA I BIOTECH": [
        "https://www.nature.com/nature.rss",
        "https://www.sciencedaily.com/rss/top/science.xml",
        "https://www.statnews.com/feed/",
        "https://phys.org/rss-feed/",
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


def fetch_single_feed(url: str, cutoff: datetime, seen_urls: set[str]) -> tuple[list[str], list[str]]:
    articles = []
    urls_found = []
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

            articles.append(f"- Tytuł: {title}\n  Opis: {summary}\n  Link: {link}")
            urls_found.append(link)
            count += 1
    except Exception as e:
        print(f"[BŁĄD RSS] {url}: {e}")
    return articles, urls_found


def fetch_batch_news(feeds_dict: dict, seen_urls: set[str]) -> tuple[str, list[str]]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=HOURS_BACK)
    region_results = {region: [] for region in feeds_dict}
    fetched_urls = []

    tasks = [(region, url) for region, urls in feeds_dict.items() for url in urls]
    with ThreadPoolExecutor(max_workers=16) as executor:
        future_map = {
            executor.submit(fetch_single_feed, url, cutoff, seen_urls): region
            for region, url in tasks
        }
        for future in as_completed(future_map):
            region = future_map[future]
            articles, urls_found = future.result()
            region_results[region].extend(articles)
            fetched_urls.extend(urls_found)

    sections = []
    for region in feeds_dict:
        if region_results[region]:
            sections.append(f"=== {region} ===\n" + "\n".join(region_results[region]))

    return "\n\n".join(sections), fetched_urls


def summarize_batch(
    raw_news: str,
    recent_reports: list[dict],
    section_names: list[str],
    role_desc: str,
    extra_rules: str,
) -> list[dict]:
    if not raw_news.strip():
        return []

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    if recent_reports:
        history_block = "\n\n---\n\n".join(
            f"[{r['timestamp']}]\n{r['text']}" for r in recent_reports
        )
    else:
        history_block = "Brak wcześniejszych raportów."

    sections_list = "\n".join(f'       - "{name}"' for name in section_names)

    prompt = f"""
    {role_desc} Przygotuj konkretny, rzetelny raport po polsku na podstawie NOWYCH DANYCH.

    ZASADY KRYTYCZNE:
    1. ZAKAZ DUBLI: Porównaj NOWE DANE z POPRZEDNIMI RAPORTAMI. Jeśli temat był już opisany i nie wnosi żadnych istotnych nowych faktów — POMIŃ GO.
    2. AKTUALIZACJE: Jeśli pojawił się ważny rozwój wcześniejszego tematu (decyzja, oficjalna reakcja, nowe dane) — ustaw "is_update": true i opisz konkretnie, co nowego się wydarzyło.
    3. LICZBA PUNKTÓW: Wybierz 5-7 najważniejszych, unikalnych wydarzeń na każdą sekcję (w sekcji AI 6-8), łącząc doniesienia różnych mediów o tym samym zdarzeniu w jeden punkt.
    4. SEKCJE (użyj DOKŁADNIE tych nazw i kolejności; pomiń sekcję tylko jeśli nie ma w niej nic nowego):
{sections_list}
    5. STYL I OBIEKTYWIZM (NAJWAŻNIEJSZE):
       - Podawaj wyłącznie czyste, weryfikowalne fakty wynikające bezpośrednio z danych źródłowych.
       - ZABRONIONE jest nadinterpretowanie, narzucanie własnej narracji, ocenianie, moralizowanie oraz używanie sensacyjnych przymiotników (np. „przełomowy”, „szokujący”, „rewolucyjny”), jeśli nie wynikają wprost z faktów.
       - {extra_rules}
    6. DŁUGOŚĆ OPISU: Każdy punkt w polu "summary" ma mieć dokładnie 3-4 konkretne zdania: co dokładnie się wydarzyło, jaki jest szerszy kontekst oparty na faktach oraz jakie są zapowiedziane lub bezpośrednie konsekwencje.
    7. LINKI: W polu "url" podaj WYŁĄCZNIE dokładny link z NOWYCH DANYCH. W "source_name" podaj krótką nazwę medium (np. "Nature", "Reuters", "CoinDesk", "IEEE Spectrum").
    8. Zwróć WYŁĄCZNIE poprawny JSON w tym schemacie (bez tagów HTML ani Markdown):
    {{
      "sections": [
        {{
          "title": "{section_names[0]}",
          "items": [
            {{
              "is_update": false,
              "headline": "Krótki, neutralny, konkretny nagłówek",
              "summary": "3-4 konkretne, faktograficzne zdania z kontekstem i konsekwencjami.",
              "source_name": "Nazwa medium",
              "url": "https://..."
            }}
          ]
        }}
      ]
    }}

    POPRZEDNIE RAPORTY (JUŻ WYSŁANE):
    {history_block}

    NOWE DANE ŹRÓDŁOWE:
    {raw_news}
    """

    max_attempts = 6
    for attempt in range(max_attempts):
        try:
            response = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )
            text = response.text.strip()
            text = re.sub(r"^```json\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
            text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
            parsed = json.loads(text, strict=False)
            return parsed.get("sections", [])
        except Exception as e:
            if attempt == max_attempts - 1:
                raise
            wait = min(15 * (attempt + 1), 60)
            print(f"Ponawiam próbę generowania AI za {wait}s ({e})... ({attempt + 1}/{max_attempts})")
            time.sleep(wait)
    return []


def render_telegram_html(sections: list[dict], now_pl: datetime) -> tuple[str, str]:
    edition = "☀️ PORANNY RAPORT ŚWIATA" if now_pl.hour < 14 else "🌆 WIECZORNY RAPORT ŚWIATA"
    date_str = now_pl.strftime("%d.%m.%Y, %H:%M")

    html_blocks = [f"<b>{html.escape(edition)} ({date_str})</b>"]
    plain_blocks = [f"{edition} ({date_str})"]

    for sec in sections:
        items = sec.get("items", [])
        if not items:
            continue

        sec_title = str(sec.get("title", "")).strip()
        html_blocks.append(f"<b>{html.escape(sec_title)}</b>")
        plain_blocks.append(sec_title)

        for item in items:
            prefix = "🔄 [AKTUALIZACJA] " if item.get("is_update") else "• "
            headline = str(item.get("headline", "")).strip()
            summary = str(item.get("summary", "")).strip()
            source = str(item.get("source_name", "Źródło")).strip() or "Źródło"
            url = str(item.get("url", "")).strip()

            h_line = f"<b>{html.escape(prefix + headline)}</b>\n{html.escape(summary)}"
            if url.startswith(("http://", "https://")):
                h_line += f' — <a href="{html.escape(url, quote=True)}">{html.escape(source)}</a>'

            html_blocks.append(h_line)
            plain_blocks.append(f"- {prefix}{headline}: {summary}")

    return "\n\n".join(html_blocks), "\n".join(plain_blocks)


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
    total = len(chunks)
    for i, chunk in enumerate(chunks, start=1):
        header = f"<i>[{i}/{total}]</i>\n\n" if total > 1 else ""
        payload = {
            "chat_id": chat_id,
            "text": header + chunk,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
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

    print("Pobieranie równoległe newsów (Część 1: Polska i Geopolityka)...")
    raw_b1, urls_b1 = fetch_batch_news(BATCH_1_FEEDS, seen_set)

    print("Pobieranie równoległe newsów (Część 2: AI, Rynki, Krypto, Cyber, Tech, Nauka)...")
    raw_b2, urls_b2 = fetch_batch_news(BATCH_2_FEEDS, seen_set | set(urls_b1))

    all_new_urls = urls_b1 + urls_b2
    if not raw_b1.strip() and not raw_b2.strip():
        print("Brak nowych artykułów od ostatniego raportu.")
    else:
        print(f"Znaleziono {len(all_new_urls)} nowych artykułów. Generuję Część 1 (Geopolityka)...")
        sections_1 = summarize_batch(
            raw_b1,
            history["recent_reports"],
            list(BATCH_1_FEEDS.keys()),
            role_desc="Jesteś bezstronnym analitykiem geopolitycznym.",
            extra_rules=(
                "Zachowaj absolutną neutralność polityczną — cytuj stanowiska stron zamiast je oceniać. "
                "Pilnuj równowagi geograficznej wewnątrz sekcji: w '🌎 AMERYKI' uwzględniaj obok USA także "
                "Amerykę Łacińską i Kanadę; w '🌍 BLISKI WSCHÓD I AFRYKA' co najmniej 2 punkty poświęć Afryce "
                "(m.in. Sahel, Afryka Wschodnia/Zachodnia, RPA); w '🌏 AZJA I INDO-PACYFIK' uwzględniaj "
                "Indie, kraje ASEAN, Chiny/Tajwan, Japonię/Koreę i Australię; w '🇪🇺 EUROPA I WSCHÓD' "
                "obok UE i Ukrainy zauważaj Bałkany, Kaukaz i Azję Centralną."
            ),
        )

        print("Generuję Część 2 (AI, Rynki, Krypto, Cyber, Robotyka/Energia, Nauka)...")
        sections_2 = summarize_batch(
            raw_b2,
            history["recent_reports"],
            list(BATCH_2_FEEDS.keys()),
            role_desc="Jesteś analitykiem rynków, technologii oraz redaktorem naukowym.",
            extra_rules=(
                "W sekcji '🧬 NAUKA I BIOTECH' stosuj rygor metodologiczny: podawaj nazwy instytucji/czasopism, "
                "konkretne liczby i etap badań (np. badania na myszach, in vitro, faza kliniczna) oraz ich ograniczenia — "
                "zero spekulacji i zero własnej narracji. W sekcjach '📊 RYNKI I MAKROEKONOMIA' oraz "
                "'🪙 KRYPTO I FINANSE CYFROWE' podawaj twarde dane i decyzje bez porad inwestycyjnych. W sekcjach '🛡️ CYBERBEZPIECZEŃSTWO, OBRONNOŚĆ I KOSMOS' oraz '⚙️ ROBOTYKA, PÓŁPRZEWODNIKI I ENERGIA' dbaj o perspektywę globalną (Azja, Europa, USA — m.in. Tajwan, Chiny, Japonia, UE) i wybieraj wyłącznie konkretne wdrożenia, incydenty i dane przemysłowe zamiast zapowiedzi PR."
            ),
        )

        all_sections = sections_1 + sections_2
        if not all_sections:
            print("Brak nowych tematów po odfiltrowaniu duplikatów.")
        else:
            html_report, plain_report = render_telegram_html(all_sections, now_pl)
            print("Wysyłanie na Telegram...")
            send_telegram(html_report)
            save_history(history, all_new_urls, plain_report, now_pl.strftime("%d.%m.%Y %H:%M"))
            print("Gotowe! Pamięć raportów zaktualizowana.")
