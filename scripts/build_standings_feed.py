#!/usr/bin/env python3
"""Build a lightweight multi-league sports standings JSON feed for METTV.

Sources (zero API keys, public JSON):
- ESPN v2 standings & single-date scoreboard endpoints (soccer, NBA, F1)
- EuroLeague / EuroCup official live v2 API (standings + completed games form)

Never outputs live match scores or match clocks (spoiler-free).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

SOCCER_LEAGUES: list[dict[str, Any]] = [
    {
        "key": "super_lig",
        "nameTr": "Trendyol Süper Lig",
        "slug": "tur.1",
        "aliases": ["Süper Lig", "Super Lig", "Trendyol Süper Lig", "Türkiye Süper Lig", "Turkish Super Lig"],
    },
    {
        "key": "champions_league",
        "nameTr": "UEFA Şampiyonlar Ligi",
        "slug": "uefa.champions",
        "aliases": ["Şampiyonlar Ligi", "Champions League", "UEFA Şampiyonlar Ligi", "UEFA Champions League"],
    },
    {
        "key": "europa_league",
        "nameTr": "UEFA Avrupa Ligi",
        "slug": "uefa.europa",
        "aliases": ["Avrupa Ligi", "Europa League", "UEFA Avrupa Ligi", "UEFA Europa League"],
    },
    {
        "key": "conference_league",
        "nameTr": "UEFA Konferans Ligi",
        "slug": "uefa.europa.conf",
        "aliases": ["Konferans Ligi", "Conference League", "UEFA Konferans Ligi", "UEFA Conference League"],
    },
    {
        "key": "premier_league",
        "nameTr": "İngiltere Premier Lig",
        "slug": "eng.1",
        "aliases": ["Premier Lig", "Premier League", "İngiltere Premier Lig", "İngiltere Premier Ligi"],
    },
    {
        "key": "la_liga",
        "nameTr": "İspanya La Liga",
        "slug": "esp.1",
        "aliases": ["La Liga", "İspanya La Liga", "LaLiga"],
    },
    {
        "key": "serie_a",
        "nameTr": "İtalya Serie A",
        "slug": "ita.1",
        "aliases": ["Serie A", "İtalya Serie A"],
    },
    {
        "key": "bundesliga",
        "nameTr": "Almanya Bundesliga",
        "slug": "ger.1",
        "aliases": ["Bundesliga", "Almanya Bundesliga"],
    },
    {
        "key": "ligue_1",
        "nameTr": "Fransa Ligue 1",
        "slug": "fra.1",
        "aliases": ["Ligue 1", "Fransa Ligue 1"],
    },
    {
        "key": "championship",
        "nameTr": "İngiltere Championship",
        "slug": "eng.2",
        "aliases": ["Championship", "İngiltere Championship", "EFL Championship"],
    },
    {
        "key": "liga_nos",
        "nameTr": "Portekiz Liga NOS",
        "slug": "por.1",
        "aliases": ["Portekiz Liga NOS", "Liga NOS", "Liga Portugal", "Primeira Liga", "Portekiz Ligi"],
    },
    {
        "key": "eredivisie",
        "nameTr": "Hollanda Eredivisie",
        "slug": "ned.1",
        "aliases": ["Eredivisie", "Hollanda Eredivisie", "Hollanda Ligi"],
    },
    {
        "key": "scottish_prem",
        "nameTr": "İskoçya Premier Lig",
        "slug": "sco.1",
        "aliases": ["İskoçya Premier Lig", "İskoçya Premiership", "Scottish Premiership"],
    },
]


def fetch_json(url: str, timeout: int = 12) -> Any:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw)


def stat_map(entry: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for s in entry.get("stats") or []:
        name = str(s.get("name") or "").strip()
        if name:
            result[name] = s
    return result


def stat_int(stats: dict[str, dict[str, Any]], key: str, default: int = 0) -> int:
    s = stats.get(key)
    if not s:
        return default
    val = s.get("value")
    if val is not None:
        try:
            return int(round(float(val)))
        except (TypeError, ValueError):
            pass
    dv = str(s.get("displayValue") or "").strip().replace("+", "").replace(",", "")
    if dv and dv != "-":
        try:
            return int(round(float(dv)))
        except (TypeError, ValueError):
            pass
    return default


def stat_float(stats: dict[str, dict[str, Any]], key: str) -> float | None:
    s = stats.get(key)
    if not s:
        return None
    val = s.get("value")
    if val is not None:
        try:
            return float(val)
        except (TypeError, ValueError):
            pass
    dv = str(s.get("displayValue") or "").strip()
    if dv and dv != "-":
        try:
            return float(dv)
        except (TypeError, ValueError):
            pass
    return None


def stat_str(stats: dict[str, dict[str, Any]], key: str) -> str:
    s = stats.get(key)
    if not s:
        return ""
    return str(s.get("displayValue") or "").strip()


def sanitize_form(raw: str) -> str:
    cleaned = "".join(ch for ch in str(raw or "").upper() if ch in ("W", "D", "L"))
    return cleaned[-5:]


def translate_soccer_zone(note: dict[str, Any] | None) -> tuple[str, str]:
    if not note:
        return "", ""
    desc = str(note.get("description") or "").strip()
    low = desc.lower()
    if not low:
        return "", ""
    if "relegation" in low:
        return "Düşme Hattı", "#EF4444"
    if "champions league" in low or "round of 16" in low:
        return "Şampiyonlar Ligi", "#10B981"
    if "europa league" in low:
        return "Avrupa Ligi", "#3B82F6"
    if "promotion" in low and "playoff" not in low:
        return "Yükselme", "#10B981"
    if any(k in low for k in ("conference", "playoff", "play-off", "qualifying", "knockout")):
        return "Play-off / Eleme", "#F59E0B"
    color = str(note.get("color") or "").strip()
    if not color.startswith("#"):
        color = "#64748B"
    return desc, color


def first_logo(obj: dict[str, Any]) -> str:
    logos = obj.get("logos") or []
    for item in logos:
        href = str(item.get("href") or "").strip()
        if href.startswith("http"):
            return href
    logo = str(obj.get("logo") or "").strip()
    return logo if logo.startswith("http") else ""


def collect_soccer_forms(slug: str) -> tuple[dict[str, str], dict[str, str]]:
    """Collect latest W/D/L form per team ID and displayName using single-date scoreboards."""
    by_id: dict[str, str] = {}
    by_name: dict[str, str] = {}

    def harvest(sb: Any) -> None:
        if not isinstance(sb, dict):
            return
        for ev in sb.get("events") or []:
            comps = ev.get("competitions") or []
            if not comps:
                continue
            for comp in comps[0].get("competitors") or []:
                form = sanitize_form(comp.get("form") or "")
                if not form:
                    continue
                team = comp.get("team") or {}
                tid = str(team.get("id") or "").strip()
                dname = str(team.get("displayName") or "").strip().lower()
                if tid and tid not in by_id:
                    by_id[tid] = form
                if dname and dname not in by_name:
                    by_name[dname] = form

    base_url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard"
    try:
        initial = fetch_json(base_url, timeout=10)
    except Exception:
        return by_id, by_name

    harvest(initial)

    today_utc = datetime.now(timezone.utc).date()
    dates: list[str] = []
    seen_dates: set[str] = set()
    leagues = initial.get("leagues") or []
    if leagues and isinstance(leagues[0], dict):
        calendar = leagues[0].get("calendar") or []
        for item in calendar:
            raw_date = item.get("startDate") if isinstance(item, dict) else item
            s = str(raw_date or "")[:10]
            if len(s) != 10:
                continue
            try:
                d = datetime.strptime(s, "%Y-%m-%d").date()
            except ValueError:
                continue
            if d <= today_utc:
                token = d.strftime("%Y%m%d")
                if token not in seen_dates:
                    seen_dates.add(token)
                    dates.append(token)

    # Newest first so the most recent form wins for each team
    recent_dates = sorted(dates, reverse=True)[:5]
    for token in recent_dates:
        if len(by_id) >= 24:
            break
        try:
            sb = fetch_json(f"{base_url}?dates={token}", timeout=8)
            harvest(sb)
        except Exception:
            continue

    return by_id, by_name


def build_soccer_league(cfg: dict[str, Any]) -> dict[str, Any] | None:
    slug = cfg["slug"]
    url = f"https://site.api.espn.com/apis/v2/sports/soccer/{slug}/standings"
    data = fetch_json(url, timeout=12)
    children = data.get("children") or []
    if not children:
        return None

    form_by_id, form_by_name = collect_soccer_forms(slug)
    season = ""
    groups: list[dict[str, Any]] = []

    for child in children:
        standings = child.get("standings") or {}
        if not season:
            season = str(standings.get("seasonDisplayName") or "").strip()
        entries = standings.get("entries") or []
        if not entries:
            continue

        rows: list[dict[str, Any]] = []
        for entry in entries:
            team = entry.get("team") or {}
            stats = stat_map(entry)
            tid = str(team.get("id") or "").strip()
            tname = str(team.get("displayName") or team.get("name") or "").strip()
            if not tname:
                continue
            rank = stat_int(stats, "rank", default=len(rows) + 1)
            played = stat_int(stats, "gamesPlayed")
            won = stat_int(stats, "wins")
            drawn = stat_int(stats, "ties")
            lost = stat_int(stats, "losses")
            gf = stat_int(stats, "pointsFor")
            ga = stat_int(stats, "pointsAgainst")
            gd = stat_int(stats, "pointDifferential", default=gf - ga)
            pts = stat_int(stats, "points")
            zone_label, zone_color = translate_soccer_zone(entry.get("note"))
            form = form_by_id.get(tid) or form_by_name.get(tname.lower()) or ""

            rows.append(
                {
                    "rank": rank,
                    "teamName": tname,
                    "shortName": str(team.get("abbreviation") or team.get("shortDisplayName") or "").strip(),
                    "logoUrl": first_logo(team),
                    "played": played,
                    "won": won,
                    "drawn": drawn,
                    "lost": lost,
                    "goalsFor": gf,
                    "goalsAgainst": ga,
                    "goalDiff": gd,
                    "points": pts,
                    "winPct": None,
                    "streak": "",
                    "form": form,
                    "zoneLabel": zone_label,
                    "zoneColor": zone_color,
                }
            )

        rows.sort(key=lambda r: (r["rank"] if r["rank"] > 0 else 999, -r["points"], -r["goalDiff"]))
        for idx, r in enumerate(rows, start=1):
            if r["rank"] <= 0:
                r["rank"] = idx

        gname = str(child.get("name") or "").strip()
        if not gname or gname.lower() in ("overall", "league table"):
            gname = "Puan Durumu"
        groups.append({"name": gname, "kind": "FOOTBALL", "rows": rows})

    if not groups:
        return None

    return {
        "key": cfg["key"],
        "nameTr": cfg["nameTr"],
        "sport": "FOOTBALL",
        "season": season,
        "espnSport": "soccer",
        "espnSlug": slug,
        "aliases": cfg["aliases"],
        "groups": groups,
    }


def collect_euroleague_forms(comp_code: str, season_code: str) -> dict[str, str]:
    forms: dict[str, list[str]] = {}
    url = f"https://api-live.euroleague.net/v2/competitions/{comp_code}/seasons/{season_code}/games?limit=500"
    try:
        payload = fetch_json(url, timeout=14)
    except Exception:
        return {}
    games = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(games, list):
        return {}

    played_games = [g for g in games if isinstance(g, dict) and g.get("played") is True]
    played_games.sort(key=lambda g: (str(g.get("date") or ""), int(g.get("round") or 0)))

    for g in played_games:
        local = g.get("local") or {}
        road = g.get("road") or {}
        l_code = str((local.get("club") or {}).get("code") or "").strip()
        r_code = str((road.get("club") or {}).get("code") or "").strip()
        l_score = local.get("score")
        r_score = road.get("score")
        if not l_code or not r_code or l_score is None or r_score is None:
            continue
        try:
            ls = int(l_score)
            rs = int(r_score)
        except (TypeError, ValueError):
            continue
        if ls == rs:
            continue
        forms.setdefault(l_code, []).append("W" if ls > rs else "L")
        forms.setdefault(r_code, []).append("W" if rs > ls else "L")

    return {code: "".join(seq[-5:]) for code, seq in forms.items()}


def build_euro_competition(
    comp_code: str,
    key: str,
    name_tr: str,
    aliases: list[str],
    is_eurocup: bool,
) -> dict[str, Any] | None:
    seasons_payload = fetch_json(
        f"https://api-live.euroleague.net/v2/competitions/{comp_code}/seasons", timeout=10
    )
    seasons = (seasons_payload.get("data") if isinstance(seasons_payload, dict) else None) or []
    if not seasons:
        return None
    season_code = str(seasons[0].get("code") or "").strip()
    season_name = str(seasons[0].get("alias") or seasons[0].get("name") or season_code).strip()

    rounds_payload = fetch_json(
        f"https://api-live.euroleague.net/v2/competitions/{comp_code}/seasons/{season_code}/rounds",
        timeout=10,
    )
    rounds = (rounds_payload.get("data") if isinstance(rounds_payload, dict) else None) or []
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    past_rounds = []
    for rd in rounds:
        rnum = rd.get("round")
        start = str(rd.get("minGameStartDate") or "")
        if rnum is not None and start and start[:19] <= now_iso:
            try:
                past_rounds.append(int(rnum))
            except (TypeError, ValueError):
                continue
    past_rounds.sort(reverse=True)
    if not past_rounds:
        past_rounds = [1]

    standings_data: list[dict[str, Any]] = []
    for rnum in past_rounds[:6]:
        try:
            res = fetch_json(
                f"https://api-live.euroleague.net/v2/competitions/{comp_code}/seasons/{season_code}/rounds/{rnum}/standings",
                timeout=10,
            )
            if isinstance(res, list) and len(res) > 0:
                standings_data = res
                break
        except Exception:
            continue

    if not standings_data:
        return None

    form_map = collect_euroleague_forms(comp_code, season_code)
    groups: list[dict[str, Any]] = []

    if is_eurocup:
        standings_data.sort(
            key=lambda g: str((g.get("group") or {}).get("rawName") or (g.get("group") or {}).get("name") or "")
        )

    for grp in standings_data:
        g_meta = grp.get("group") or {}
        raw_name = str(g_meta.get("rawName") or "").strip()
        if is_eurocup:
            g_name = f"Grup {raw_name}" if raw_name else str(g_meta.get("name") or "Grup").replace("Group", "Grup")
        else:
            g_name = "Normal Sezon"

        rows: list[dict[str, Any]] = []
        for item in grp.get("standings") or []:
            club = item.get("club") or {}
            st = item.get("data") or {}
            code = str(club.get("code") or "").strip()
            tname = str(club.get("abbreviatedName") or club.get("editorialName") or club.get("name") or "").strip()
            if not tname:
                continue
            rank = int(st.get("position") or (len(rows) + 1))
            played = int(st.get("gamesPlayed") or 0)
            won = int(st.get("gamesWon") or 0)
            lost = int(st.get("gamesLost") or 0)
            pf = int(st.get("pointsFavour") or 0)
            pa = int(st.get("pointsAgainst") or 0)
            pct = round(won / played, 3) if played > 0 else 0.0
            logo = str((club.get("images") or {}).get("crest") or "").strip()

            if is_eurocup:
                if rank <= 2:
                    zl, zc = "Çeyrek Final", "#10B981"
                elif rank <= 6:
                    zl, zc = "Play-off", "#3B82F6"
                else:
                    zl, zc = "", ""
            else:
                if rank <= 6:
                    zl, zc = "Play-off", "#10B981"
                elif rank <= 10:
                    zl, zc = "Play-In", "#F59E0B"
                else:
                    zl, zc = "", ""

            rows.append(
                {
                    "rank": rank,
                    "teamName": tname,
                    "shortName": str(club.get("tvCode") or code).strip(),
                    "logoUrl": logo if logo.startswith("http") else "",
                    "played": played,
                    "won": won,
                    "drawn": 0,
                    "lost": lost,
                    "goalsFor": pf,
                    "goalsAgainst": pa,
                    "goalDiff": pf - pa,
                    "points": won,
                    "winPct": pct,
                    "streak": "",
                    "form": form_map.get(code, ""),
                    "zoneLabel": zl,
                    "zoneColor": zc,
                }
            )

        rows.sort(key=lambda r: (r["rank"], -r["won"], -r["goalDiff"]))
        if rows:
            groups.append({"name": g_name, "kind": "BASKETBALL", "rows": rows})

    if not groups:
        return None

    return {
        "key": key,
        "nameTr": name_tr,
        "sport": "BASKETBALL",
        "season": season_name,
        "espnSport": "",
        "espnSlug": "",
        "aliases": aliases,
        "groups": groups,
    }


def collect_nba_forms() -> tuple[dict[str, str], dict[str, str]]:
    """Build last-5 W/L form for NBA teams strictly from completed games."""
    seq_by_id: dict[str, list[tuple[str, str]]] = {}
    seq_by_name: dict[str, list[tuple[str, str]]] = {}
    today_utc = datetime.now(timezone.utc).date()

    for delta in range(10, -1, -1):
        day = today_utc - timedelta(days=delta)
        token = day.strftime("%Y%m%d")
        url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={token}"
        try:
            sb = fetch_json(url, timeout=8)
        except Exception:
            continue
        for ev in sb.get("events") or []:
            comps = ev.get("competitions") or []
            if not comps:
                continue
            comp = comps[0]
            if not ((comp.get("status") or {}).get("type") or {}).get("completed", False):
                continue
            ev_date = str(ev.get("date") or token)
            for team_entry in comp.get("competitors") or []:
                winner = team_entry.get("winner")
                if winner is None:
                    continue
                res = "W" if winner else "L"
                team = team_entry.get("team") or {}
                tid = str(team.get("id") or "").strip()
                dname = str(team.get("displayName") or "").strip().lower()
                if tid:
                    seq_by_id.setdefault(tid, []).append((ev_date, res))
                if dname:
                    seq_by_name.setdefault(dname, []).append((ev_date, res))

    def finalize(src: dict[str, list[tuple[str, str]]]) -> dict[str, str]:
        out: dict[str, str] = {}
        for k, items in src.items():
            items.sort(key=lambda x: x[0])
            out[k] = "".join(r for _, r in items[-5:])
        return out

    return finalize(seq_by_id), finalize(seq_by_name)


def build_nba_league() -> dict[str, Any] | None:
    data = fetch_json("https://site.api.espn.com/apis/v2/sports/basketball/nba/standings", timeout=12)
    children = data.get("children") or []
    if not children:
        return None

    form_by_id, form_by_name = collect_nba_forms()
    season = ""
    groups: list[dict[str, Any]] = []

    for child in children:
        standings = child.get("standings") or {}
        if not season:
            season = str(standings.get("seasonDisplayName") or "").strip()
        raw_name = str(child.get("name") or "").strip()
        g_name = (
            "Doğu Konferansı"
            if "east" in raw_name.lower()
            else ("Batı Konferansı" if "west" in raw_name.lower() else raw_name)
        )

        rows: list[dict[str, Any]] = []
        for entry in standings.get("entries") or []:
            team = entry.get("team") or {}
            stats = stat_map(entry)
            tid = str(team.get("id") or "").strip()
            tname = str(team.get("displayName") or team.get("name") or "").strip()
            if not tname:
                continue
            wins = stat_int(stats, "wins")
            losses = stat_int(stats, "losses")
            played = wins + losses
            seed = stat_int(stats, "playoffSeed", default=0)
            pct = stat_float(stats, "winPercent")
            if pct is None:
                pct = round(wins / played, 3) if played > 0 else 0.0
            else:
                pct = round(pct, 3)
            pf = stat_int(stats, "pointsFor")
            pa = stat_int(stats, "pointsAgainst")
            gd = stat_int(stats, "pointDifferential", default=pf - pa)
            streak = stat_str(stats, "streak")
            form = form_by_id.get(tid) or form_by_name.get(tname.lower()) or ""

            rows.append(
                {
                    "rank": seed if seed > 0 else 999,
                    "teamName": tname,
                    "shortName": str(team.get("abbreviation") or "").strip(),
                    "logoUrl": first_logo(team),
                    "played": played,
                    "won": wins,
                    "drawn": 0,
                    "lost": losses,
                    "goalsFor": pf,
                    "goalsAgainst": pa,
                    "goalDiff": gd,
                    "points": wins,
                    "winPct": pct,
                    "streak": streak,
                    "form": form,
                    "zoneLabel": "",
                    "zoneColor": "",
                }
            )

        rows.sort(key=lambda r: (r["rank"], -(r["winPct"] or 0.0), -r["won"], -r["goalDiff"]))
        for idx, r in enumerate(rows, start=1):
            r["rank"] = idx
            if idx <= 6:
                r["zoneLabel"] = "Play-off"
                r["zoneColor"] = "#10B981"
            elif idx <= 10:
                r["zoneLabel"] = "Play-In"
                r["zoneColor"] = "#F59E0B"

        if rows:
            groups.append({"name": g_name, "kind": "BASKETBALL", "rows": rows})

    if not groups:
        return None

    return {
        "key": "nba",
        "nameTr": "NBA",
        "sport": "BASKETBALL",
        "season": season,
        "espnSport": "basketball",
        "espnSlug": "nba",
        "aliases": ["NBA", "Amerikan Basketbol Ligi"],
        "groups": groups,
    }


def build_f1_league() -> dict[str, Any] | None:
    data = fetch_json("https://site.api.espn.com/apis/v2/sports/racing/f1/standings", timeout=12)
    children = data.get("children") or []
    if not children:
        return None

    season = ""
    groups: list[dict[str, Any]] = []

    for child in children:
        standings = child.get("standings") or {}
        if not season:
            season = str(standings.get("seasonDisplayName") or "").strip()
        raw_name = str(child.get("name") or "").strip().lower()
        is_driver = "driver" in raw_name
        g_name = "Pilotlar" if is_driver else "Markalar"
        kind = "MOTORSPORT_DRIVER" if is_driver else "MOTORSPORT_CONSTRUCTOR"

        rows: list[dict[str, Any]] = []
        for entry in standings.get("entries") or []:
            stats = stat_map(entry)
            if is_driver:
                athlete = entry.get("athlete") or {}
                team = entry.get("team") or {}
                name = str(athlete.get("displayName") or athlete.get("fullName") or "").strip()
                short = str(athlete.get("shortName") or team.get("displayName") or "").strip()
                logo = first_logo(team) or str((athlete.get("flag") or {}).get("href") or "").strip()
                pts = stat_int(stats, "championshipPts", default=stat_int(stats, "points"))
            else:
                team = entry.get("team") or {}
                name = str(team.get("displayName") or team.get("name") or "").strip()
                short = str(team.get("abbreviation") or "").strip()
                logo = first_logo(team)
                pts = stat_int(stats, "points", default=stat_int(stats, "championshipPts"))
            if not name:
                continue
            rank = stat_int(stats, "rank", default=len(rows) + 1)
            rows.append(
                {
                    "rank": rank if rank > 0 else 999,
                    "teamName": name,
                    "shortName": short,
                    "logoUrl": logo if logo.startswith("http") else "",
                    "played": 0,
                    "won": 0,
                    "drawn": 0,
                    "lost": 0,
                    "goalsFor": 0,
                    "goalsAgainst": 0,
                    "goalDiff": 0,
                    "points": pts,
                    "winPct": None,
                    "streak": "",
                    "form": "",
                    "zoneLabel": "Lider" if rank == 1 else "",
                    "zoneColor": "#F59E0B" if rank == 1 else "",
                }
            )

        rows.sort(key=lambda r: (r["rank"], -r["points"]))
        for idx, r in enumerate(rows, start=1):
            r["rank"] = idx

        if rows:
            groups.append({"name": g_name, "kind": kind, "rows": rows})

    if not groups:
        return None

    return {
        "key": "f1",
        "nameTr": "Formula 1",
        "sport": "MOTORSPORT",
        "season": season,
        "espnSport": "racing",
        "espnSlug": "f1",
        "aliases": ["Formula 1", "F1", "Formula 1 Dünya Şampiyonası"],
        "groups": groups,
    }


def build_all() -> dict[str, Any]:
    tasks: list[tuple[str, Any]] = []
    for cfg in SOCCER_LEAGUES:
        tasks.append((cfg["key"], lambda c=cfg: build_soccer_league(c)))
    tasks.append(
        (
            "euroleague",
            lambda: build_euro_competition(
                comp_code="E",
                key="euroleague",
                name_tr="EuroLeague",
                aliases=["Euroleague", "EuroLeague", "Turkish Airlines EuroLeague", "THY EuroLeague"],
                is_eurocup=False,
            ),
        )
    )
    tasks.append(
        (
            "eurocup",
            lambda: build_euro_competition(
                comp_code="U",
                key="eurocup",
                name_tr="EuroCup",
                aliases=["Eurocup", "EuroCup", "BKT EuroCup"],
                is_eurocup=True,
            ),
        )
    )
    tasks.append(("nba", build_nba_league))
    tasks.append(("f1", build_f1_league))

    results: dict[str, dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        future_to_key = {pool.submit(fn): key for key, fn in tasks}
        for fut in concurrent.futures.as_completed(future_to_key):
            key = future_to_key[fut]
            try:
                league = fut.result()
                if league:
                    results[key] = league
                    row_total = sum(len(g["rows"]) for g in league["groups"])
                    print(f"[OK] {key}: {len(league['groups'])} group(s), {row_total} rows")
                else:
                    print(f"[SKIP] {key}: empty standings", file=sys.stderr)
            except Exception as exc:
                print(f"[ERR] {key}: {exc}", file=sys.stderr)

    order = [key for key, _ in tasks]
    leagues = [results[k] for k in order if k in results]
    return {
        "schemaVersion": 1,
        "generatedAtEpochMs": int(time.time() * 1000),
        "source": "espn+euroleague",
        "leagues": leagues,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build METTV multi-league standings.json")
    parser.add_argument("--output", required=True, help="Output JSON path")
    args = parser.parse_args()

    payload = build_all()
    if len(payload["leagues"]) < 5:
        print(f"Too few leagues generated: {len(payload['leagues'])}", file=sys.stderr)
        return 1

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"Wrote {len(payload['leagues'])} leagues to {out_path} ({out_path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
