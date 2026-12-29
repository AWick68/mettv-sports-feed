#!/usr/bin/env python3
"""Build a lightweight daily sports broadcast schedule JSON (today + tomorrow, TSİ).

Primary source: sporekrani.com (Turkish TV broadcaster listings).
Fallback source: ESPN public scoreboard API with known Turkish broadcaster hints.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None  # type: ignore[assignment]

TSI = timezone(timedelta(hours=3))
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

SPORT_DURATIONS_MIN = {
    "FOOTBALL": 125,
    "BASKETBALL": 140,
    "VOLLEYBALL": 120,
    "MOTORSPORT": 120,
    "TENNIS": 150,
    "COMBAT": 180,
    "OTHER": 120,
}

EXCLUDED_SPORT_LABELS = {
    "programlar",
    "spor programi",
    "spor programı",
    "haber",
    "haberler",
    "ozet",
    "özet",
}

EXCLUDED_LEAGUE_KEYWORDS = (
    "spor program",
    "futbol program",
    "basketbol program",
    "voleybol program",
    "tartisma",
    "tartışma",
    "belgesel",
    "magazin",
    "ozet",
    "özet",
    "tekrar",
)

LOCAL_LEAGUE_KEYWORDS = (
    "super lig",
    "süper lig",
    "trendyol 1. lig",
    "tff 1. lig",
    "tff 2. lig",
    "tff 3. lig",
    "1. lig",
    "2. lig",
    "3. lig",
    "turkiye kupasi",
    "türkiye kupası",
    "ziraat",
    "turkiye super kupa",
    "türkiye süper kupa",
    "basketbol super lig",
    "basketbol süper lig",
    "bsl",
    "turkiye sigorta",
    "türkiye sigorta",
    "tbl",
    "tb2l",
    "kbsl",
    "ing kadinlar",
    "ing kadınlar",
    "turkiye kupasi basketbol",
    "sultanlar ligi",
    "efeler ligi",
    "kupa voley",
    "axa sigorta",
    "vodafone sultanlar",
    "sms grup efeler",
    "kadin futbol super lig",
    "kadın futbol süper lig",
    "gencler ligi",
    "kizlar basketbol",
    "kadinlar basketbol",
    "tbf",
)

LOCAL_TEAM_KEYWORDS = (
    "galatasaray",
    "fenerbahce",
    "fenerbahçe",
    "besiktas",
    "beşiktaş",
    "trabzonspor",
    "basaksehir",
    "başakşehir",
    "samsunspor",
    "goztepe",
    "göztepe",
    "eyupspor",
    "eyüpspor",
    "konyaspor",
    "antalyaspor",
    "alanyaspor",
    "kasimpasa",
    "kasımpaşa",
    "kayserispor",
    "sivasspor",
    "rizespor",
    "gaziantep",
    "hatayspor",
    "adana demir",
    "bodrum",
    "kocaelispor",
    "genclerbirligi",
    "gençlerbirliği",
    "ankaragucu",
    "ankaragücü",
    "bursaspor",
    "altay",
    "anadolu efes",
    "karsiyaka",
    "karşıyaka",
    "bahcesehir",
    "bahçeşehir",
    "turk telekom",
    "türk telekom",
    "tofas",
    "tofaş",
    "darussafaka",
    "darüşşafaka",
    "petkim",
    "bursaspor basket",
    "vakifbank",
    "vakıfbank",
    "eczacibasi",
    "eczacıbaşı",
    "ziraat bankkart",
    "halkbank",
    "arkas",
    "kuzeyboru",
    "thy ",
    "turk hava yollari",
    "turkiye",
    "türkiye",
    "milli takim",
    "milli takım",
    "a milli",
    "u21 turkiye",
    "u19 turkiye",
    "u17 turkiye",
    "botas",
    "emlak konut",
    "nesibe aydin",
    "ted kolejliler",
    "ormanspor",
    "turgutlu",
    "cayirova",
    "erokspor",
)

MAJOR_LEAGUE_KEYWORDS = (
    "sampiyonlar ligi",
    "şampiyonlar ligi",
    "champions league",
    "avrupa ligi",
    "europa league",
    "konferans ligi",
    "conference league",
    "premier lig",
    "premier league",
    "la liga",
    "serie a",
    "bundesliga",
    "ligue 1",
    "euroleague",
    "eurocup",
    "nba",
    "formula 1",
    "f1 ",
    "motogp",
    "grand slam",
    "wimbledon",
    "roland garros",
    "us open",
    "australian open",
    "atp",
    "wta",
    "ufc",
    "dunya kupasi",
    "dünya kupası",
    "world cup",
    "euro 20",
    "nations league",
    "uluslar ligi",
    "milletler ligi",
)

ESPN_FALLBACK_LEAGUES = [
    ("soccer/tur.1", "FOOTBALL", "Trendyol Süper Lig", True, 0, ["beIN Sports 1"]),
    ("soccer/uefa.champions", "FOOTBALL", "UEFA Şampiyonlar Ligi", False, 0, ["TRT 1", "Tabii Spor"]),
    ("soccer/uefa.europa", "FOOTBALL", "UEFA Avrupa Ligi", False, 1, ["TRT 1", "Tabii Spor"]),
    ("soccer/uefa.europa.conf", "FOOTBALL", "UEFA Konferans Ligi", False, 1, ["TRT 1", "Tabii Spor"]),
    ("soccer/eng.1", "FOOTBALL", "İngiltere Premier Lig", False, 1, ["beIN Sports 3"]),
    ("soccer/esp.1", "FOOTBALL", "İspanya La Liga", False, 1, ["S Sport"]),
    ("soccer/ita.1", "FOOTBALL", "İtalya Serie A", False, 1, ["S Sport 2"]),
    ("soccer/ger.1", "FOOTBALL", "Almanya Bundesliga", False, 1, ["Tivibu Spor 1", "beIN Sports 4"]),
    ("soccer/fra.1", "FOOTBALL", "Fransa Ligue 1", False, 1, ["beIN Sports 4"]),
    ("basketball/nba", "BASKETBALL", "NBA", False, 1, ["S Sport", "NBA TV"]),
    ("racing/f1", "MOTORSPORT", "Formula 1", False, 1, ["beIN Sports 4"]),
    ("mma/ufc", "COMBAT", "UFC", False, 1, ["S Sport Plus"]),
]


def fold_tr(text: str) -> str:
    return (
        text.lower()
        .replace("ı", "i")
        .replace("İ", "i")
        .replace("ş", "s")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ç", "c")
    )


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", fold_tr(text)).strip("-")
    return s[:64] if s else "event"


def _match_sport_label(s: str) -> str | None:
    if any(k in s for k in ("basket", "nba", "euroleague", "eurocup", "bsl", "kbsl", "tbf")):
        return "BASKETBALL"
    if any(k in s for k in ("voley", "volley", "sultanlar", "efeler", "kupa voley")):
        return "VOLLEYBALL"
    if any(k in s for k in ("motor", "formula", "f1", "motogp", "rally", "ralli", "nascar", "indycar")):
        return "MOTORSPORT"
    if any(k in s for k in ("tenis", "tennis", "atp", "wta", "wimbledon", "roland garros", "grand slam")):
        return "TENNIS"
    if any(k in s for k in ("boks", "box", "mma", "ufc", "dovus", "gures", "kickboks", "muay thai", "karate", "tekvando", "judo")):
        return "COMBAT"
    if any(k in s for k in ("futbol", "soccer", "football", "super lig", "sampiyonlar ligi", "premier", "la liga", "serie a", "bundesliga", "ligue 1")):
        return "FOOTBALL"
    return None


def normalize_sport(raw_sport: str, raw_league: str, raw_title: str) -> str:
    rs = fold_tr(raw_sport)
    if rs:
        direct = _match_sport_label(rs)
        if direct is not None:
            return direct
    combined = fold_tr(f"{raw_sport} {raw_league}")
    matched = _match_sport_label(combined)
    if matched is not None:
        return matched
    t = fold_tr(raw_title)
    if any(k in t for k in ("ufc", "grand prix", "gp")):
        return "COMBAT" if "ufc" in t else "MOTORSPORT"
    return "OTHER"


def is_excluded_show(raw_sport: str, raw_league: str, raw_title: str) -> bool:
    sport_f = fold_tr(raw_sport).strip()
    if sport_f in EXCLUDED_SPORT_LABELS:
        return True
    league_f = fold_tr(raw_league).strip()
    if any(k in league_f for k in EXCLUDED_LEAGUE_KEYWORDS):
        return True
    if "program" in sport_f and " - " not in raw_title and " vs " not in fold_tr(raw_title):
        return True
    return False


def is_local_event(league: str, title: str) -> bool:
    league_f = fold_tr(league)
    title_f = f" {fold_tr(title)} "
    if any(k in league_f for k in LOCAL_LEAGUE_KEYWORDS):
        return True
    if any(k in title_f for k in LOCAL_TEAM_KEYWORDS):
        return True
    return False


def compute_priority(is_local: bool, league: str, title: str) -> int:
    combined = fold_tr(f"{league} {title}")
    if is_local:
        return 0
    if "sampiyonlar ligi" in combined or "champions league" in combined:
        return 0
    if any(k in combined for k in MAJOR_LEAGUE_KEYWORDS):
        return 1
    if any(k in combined for k in ("final", "yari final", "yarı final", "derbi")):
        return 0
    return 2


def fetch_url(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        clean = html.unescape(item).strip()
        if not clean:
            continue
        key = fold_tr(clean)
        if key not in seen:
            seen.add(key)
            out.append(clean)
    return out


def parse_sporekrani_html(page_html: str, date_str: str) -> list[dict[str, Any]]:
    if BeautifulSoup is None:
        return []
    soup = BeautifulSoup(page_html, "html.parser")
    events: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for row in soup.select(".event-list__row"):
        time_el = row.select_one(".event-list__time")
        name_el = row.select_one(".event-list__name")
        if time_el is None or name_el is None:
            continue

        time_tr = time_el.get_text(" ", strip=True)
        m_time = re.match(r"^(\d{1,2}):(\d{2})$", time_tr)
        if not m_time:
            continue
        hh, mm = int(m_time.group(1)), int(m_time.group(2))
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            continue
        time_tr = f"{hh:02d}:{mm:02d}"

        title = re.sub(r"\s+", " ", name_el.get_text(" ", strip=True)).strip()
        if not title:
            continue

        league_el = row.select_one(".event-list__league")
        league = re.sub(r"\s+", " ", league_el.get_text(" ", strip=True)).strip() if league_el else ""

        sport_img = row.select_one("img.event-list__sport-icon")
        raw_sport = ""
        if sport_img is not None:
            raw_sport = str(sport_img.get("alt") or sport_img.get("title") or "").strip()

        if is_excluded_show(raw_sport, league, title):
            continue

        channels_raw: list[str] = []
        for img in row.select(".event-list__channels-mobile img"):
            alt = str(img.get("alt") or img.get("title") or "").strip()
            if alt:
                channels_raw.append(alt)
        if not channels_raw:
            for img in row.select(".event-list__channels img"):
                alt = str(img.get("alt") or img.get("title") or "").strip()
                if alt:
                    channels_raw.append(alt)
        channels = dedupe_preserve_order(channels_raw)

        sport = normalize_sport(raw_sport, league, title)
        local = is_local_event(league, title)
        priority = compute_priority(local, league, title)

        start_dt = datetime.strptime(f"{date_str} {time_tr}", "%Y-%m-%d %H:%M").replace(tzinfo=TSI)
        start_ms = int(start_dt.timestamp() * 1000)
        end_ms = start_ms + SPORT_DURATIONS_MIN.get(sport, 120) * 60_000

        event_id = f"{date_str}_{hh:02d}{mm:02d}_{slugify(title)}"
        if event_id in seen_ids:
            continue
        seen_ids.add(event_id)

        events.append(
            {
                "id": event_id,
                "date": date_str,
                "timeTr": time_tr,
                "startEpochMs": start_ms,
                "endEpochMs": end_ms,
                "sport": sport,
                "league": league or raw_sport or "Spor",
                "title": title,
                "isLocal": local,
                "priority": priority,
                "channels": channels,
            }
        )

    return events


def fetch_espn_fallback(date_str: str) -> list[dict[str, Any]]:
    yyyymmdd = date_str.replace("-", "")
    events: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for path, sport, league_label, default_local, default_prio, default_channels in ESPN_FALLBACK_LEAGUES:
        url = f"https://site.api.espn.com/apis/site/v2/sports/{path}/scoreboard?dates={yyyymmdd}"
        try:
            payload = json.loads(fetch_url(url, timeout=15))
        except Exception as exc:
            print(f"[warn] ESPN fallback failed for {path} ({date_str}): {exc}", file=sys.stderr)
            continue

        for ev in payload.get("events", []) or []:
            raw_date = str(ev.get("date") or "").strip()
            name = str(ev.get("name") or ev.get("shortName") or "").strip()
            if not raw_date or not name:
                continue
            try:
                dt_utc = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
                dt_tr = dt_utc.astimezone(TSI)
            except ValueError:
                continue

            ev_date = dt_tr.strftime("%Y-%m-%d")
            time_tr = dt_tr.strftime("%H:%M")
            start_ms = int(dt_tr.timestamp() * 1000)
            end_ms = start_ms + SPORT_DURATIONS_MIN.get(sport, 120) * 60_000

            comps = ev.get("competitions") or []
            if comps and isinstance(comps[0], dict):
                competitors = comps[0].get("competitors") or []
                home = next((c for c in competitors if c.get("homeAway") == "home"), None)
                away = next((c for c in competitors if c.get("homeAway") == "away"), None)
                if home and away:
                    h_name = str((home.get("team") or {}).get("displayName") or "").strip()
                    a_name = str((away.get("team") or {}).get("displayName") or "").strip()
                    if h_name and a_name:
                        name = f"{h_name} - {a_name}"

            local = default_local or is_local_event(league_label, name)
            priority = 0 if local else default_prio
            event_id = f"{ev_date}_{dt_tr.strftime('%H%M')}_{slugify(name)}"
            if event_id in seen_ids:
                continue
            seen_ids.add(event_id)

            events.append(
                {
                    "id": event_id,
                    "date": ev_date,
                    "timeTr": time_tr,
                    "startEpochMs": start_ms,
                    "endEpochMs": end_ms,
                    "sport": sport,
                    "league": league_label,
                    "title": name,
                    "isLocal": local,
                    "priority": priority,
                    "channels": list(default_channels),
                }
            )

    return events


def _fetch_day_events(
    date_str: str,
    include_homepage_fallback: bool,
    sources_used: list[str],
) -> list[dict[str, Any]]:
    day_events: list[dict[str, Any]] = []
    primary_urls = (
        [f"https://www.sporekrani.com/home/day/{date_str}", "https://www.sporekrani.com/"]
        if include_homepage_fallback
        else [f"https://www.sporekrani.com/home/day/{date_str}"]
    )
    for url in primary_urls:
        try:
            page = fetch_url(url, timeout=20)
            parsed = parse_sporekrani_html(page, date_str)
            if parsed:
                day_events = parsed
                if "sporekrani" not in sources_used:
                    sources_used.append("sporekrani")
                break
        except (urllib.error.URLError, TimeoutError, Exception) as exc:
            print(f"[warn] Primary fetch failed for {url}: {exc}", file=sys.stderr)

    if not day_events:
        fallback = fetch_espn_fallback(date_str)
        if fallback:
            day_events = fallback
            if "espn" not in sources_used:
                sources_used.append("espn")

    return day_events


def build_feed(now_tr: datetime | None = None) -> dict[str, Any]:
    now_tr = now_tr or datetime.now(TSI)
    now_ms = int(now_tr.timestamp() * 1000)
    today = now_tr.date()
    dates = [today.isoformat(), (today + timedelta(days=1)).isoformat()]

    all_events: list[dict[str, Any]] = []
    sources_used: list[str] = []

    # Keep still-live matches that kicked off before midnight (TSİ 00:00–04:59 window)
    if now_tr.hour < 5:
        yesterday_str = (today - timedelta(days=1)).isoformat()
        yesterday_events = _fetch_day_events(
            date_str=yesterday_str,
            include_homepage_fallback=False,
            sources_used=sources_used,
        )
        carryover_live = [ev for ev in yesterday_events if ev.get("endEpochMs", 0) > now_ms]
        if carryover_live:
            print(
                f"[info] Carrying over {len(carryover_live)} still-live event(s) from {yesterday_str}",
                file=sys.stderr,
            )
            all_events.extend(carryover_live)

    for idx, date_str in enumerate(dates):
        day_events = _fetch_day_events(
            date_str=date_str,
            include_homepage_fallback=(idx == 0),
            sources_used=sources_used,
        )
        all_events.extend(day_events)

    # Deduplicate by id across days just in case
    deduped: dict[str, dict[str, Any]] = {}
    for ev in all_events:
        deduped.setdefault(ev["id"], ev)

    sorted_events = sorted(
        deduped.values(),
        key=lambda e: (e["startEpochMs"], e["priority"], fold_tr(e["title"])),
    )

    return {
        "schemaVersion": 1,
        "generatedAtEpochMs": now_ms,
        "timezone": "Europe/Istanbul",
        "source": "+".join(sources_used) if sources_used else "none",
        "dates": dates,
        "events": sorted_events,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate daily sports broadcast JSON feed")
    parser.add_argument("--output", required=True, help="Output JSON file path")
    args = parser.parse_args()

    out_path = Path(args.output)
    feed = build_feed()
    event_count = len(feed["events"])
    print(f"[info] Generated {event_count} events from source={feed['source']} for dates={feed['dates']}")

    if event_count == 0:
        if out_path.exists():
            try:
                existing = json.loads(out_path.read_text(encoding="utf-8"))
                if existing.get("events"):
                    print("[warn] Keeping existing non-empty feed because new fetch returned 0 events", file=sys.stderr)
                    return 0
            except Exception:
                pass
        print("[error] Feed returned 0 events and no valid existing file is present", file=sys.stderr)
        return 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(feed, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp_path, out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
