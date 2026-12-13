import asyncio
import json
import logging
import os
import re
import time
from datetime import datetime

import aiohttp
from bs4 import BeautifulSoup

from . import utils
from .services import service_manager

# Constants for request handling
# 10 seconds per request; give up connecting after 5 so an unreachable host
# fails fast instead of eating the whole budget.
TIMEOUT = aiohttp.ClientTimeout(total=10, sock_connect=5)
MAX_RETRIES = 3
RETRY_DELAY = 1  # seconds between retries

# BGA login. BGA sends anonymous visitors of a game page to /account?warn&redirect=...
BGA_BASE = "https://en.boardgamearena.com"
BGA_LOGIN_PAGE = f"{BGA_BASE}/account"
BGA_LOGIN_URL = f"{BGA_BASE}/account/auth/loginUserWithPassword.html"
BGA_TABLEINFOS_URL = f"{BGA_BASE}/table/table/tableinfos.html"
# After a failed login, wait this long before trying again so the per-minute
# polling loop can't trip BGA's "Too many attempts" lockout.
LOGIN_RETRY_COOLDOWN = 15 * 60  # seconds

_REQUEST_TOKEN_RE = re.compile(r"requestToken:\s*'([0-9A-Za-z]+)'")
# Game pages must be fetched from boardgamearena.com itself. Logged in, BGA
# redirects en.boardgamearena.com/<server>/<game> to <server>.boardgamearena.com,
# which doesn't answer (seen Dec 2026).
_BGA_SUBDOMAIN_RE = re.compile(r"^https?://[\w-]+\.boardgamearena\.com", re.IGNORECASE)
_GAME_URL_RE = re.compile(r"boardgamearena\.com/\d+/[\w-]+\?(?:[^#]*&)?table=\d+")

_login_lock = asyncio.Lock()
_last_login_failure = 0.0


class BGALoginRequired(Exception):
    """BGA wants a logged-in user for this page and the bot could not log in."""


def _session():
    if not service_manager.http_session:
        raise RuntimeError("HTTP session not initialized")
    return service_manager.http_session


def _is_login_redirect(final_url):
    host = final_url.host or ""
    return host.endswith("boardgamearena.com") and final_url.path.rstrip("/") == "/account"


async def _get(url, headers=None):
    """GET with retry on network errors. Returns (text, final URL after redirects)."""
    for attempt in range(MAX_RETRIES):
        try:
            async with _session().get(url, timeout=TIMEOUT, headers=headers) as response:
                return await response.text(), response.url
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            if attempt == MAX_RETRIES - 1:  # Last attempt
                reason = f"{type(e).__name__}: {e}"
                logging.error(f"Failed to fetch {url} after {MAX_RETRIES} attempts: {reason}")
                raise RuntimeError(f"Could not reach {url}: {reason}") from e
            await asyncio.sleep(RETRY_DELAY)  # Wait before retrying


async def login_to_bga():
    """Log the shared HTTP session in to BGA with BGA_USERNAME / BGA_PASSWORD.

    Returns True on success. Never logs the password.
    """
    global _last_login_failure
    username = os.getenv("BGA_USERNAME")
    password = os.getenv("BGA_PASSWORD")
    if not username or not password:
        logging.warning("[BGA] BGA_USERNAME / BGA_PASSWORD not set; cannot log in to BGA")
        return False

    async with _login_lock:
        since_failure = time.monotonic() - _last_login_failure
        if _last_login_failure and since_failure < LOGIN_RETRY_COOLDOWN:
            logging.warning(
                f"[BGA] Last login failed {int(since_failure)}s ago; "
                f"waiting {LOGIN_RETRY_COOLDOWN}s between attempts"
            )
            return False

        # Drop old BGA cookies first. A leftover anonymous session cookie on
        # boardgamearena.com makes BGA ignore the new login there and bounce
        # game pages to en.boardgamearena.com and on to an unreachable server.
        _session().cookie_jar.clear(lambda c: "boardgamearena.com" in (c["domain"] or ""))
        try:
            page, _ = await _get(BGA_LOGIN_PAGE)
            match = _REQUEST_TOKEN_RE.search(page)
            if not match:
                logging.error("[BGA] Login failed: no request token on the account page")
                _last_login_failure = time.monotonic()
                return False
            token = match.group(1)

            form = {
                "username": username,
                "password": password,
                "remember_me": "true",
                "request_token": token,
            }
            async with _session().post(
                BGA_LOGIN_URL, data=form, headers={"X-Request-Token": token}, timeout=TIMEOUT
            ) as response:
                body = await response.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError, ValueError) as e:
            logging.error(f"[BGA] Login request failed: {e}")
            _last_login_failure = time.monotonic()
            return False

        data = body.get("data") if isinstance(body, dict) else None
        if body.get("status") == 1 and isinstance(data, dict) and data.get("success"):
            logging.info(f"[BGA] Logged in to BGA as {data.get('username', username)}")
            _last_login_failure = 0.0
            return True

        reason = body.get("error") or (data or {}).get("message") or "unknown reason"
        if isinstance(data, dict) and data.get("wait_until"):
            reason = f"too many attempts, BGA says wait until {data['wait_until']}"
        logging.error(f"[BGA] Login rejected: {reason}")
        _last_login_failure = time.monotonic()
        return False


async def _make_request(url):
    """Fetch a page, logging in to BGA first if BGA redirects to its login page."""
    text, final_url = await _get(url)
    if _is_login_redirect(final_url):
        logging.info(f"[BGA] {url} needs a login; logging in")
        if await login_to_bga():
            text, final_url = await _get(url)
        if _is_login_redirect(final_url):
            raise BGALoginRequired(url)
    return text


async def resolveGameUrl(url):
    """Turn any BGA table link into the game-page URL the scraper reads.

    Game-page links (https://boardgamearena.com/6/barrage?table=123) are returned
    as they are. Table links (/table?table=123, /tableview?table=123) are looked up
    through BGA's tableinfos call, which gives the game's server and name.
    """
    if _GAME_URL_RE.search(url):
        return _BGA_SUBDOMAIN_RE.sub("https://boardgamearena.com", url.strip())
    table_id = utils.extractGameId(url)
    if not table_id:
        raise ValueError(f"No table id in {url}")

    page = await _make_request(f"{BGA_BASE}/table?table={table_id}")
    match = _REQUEST_TOKEN_RE.search(page)
    if not match:
        raise RuntimeError("No request token on the BGA table page")

    text, _ = await _get(
        f"{BGA_TABLEINFOS_URL}?id={table_id}",
        headers={"X-Request-Token": match.group(1), "X-Requested-With": "XMLHttpRequest"},
    )
    try:
        body = json.loads(text)
    except ValueError as e:
        raise RuntimeError(f"tableinfos returned something that is not JSON: {text[:200]}") from e
    data = body.get("data") if isinstance(body, dict) else None
    if body.get("status") != 1 or not isinstance(data, dict):
        raise RuntimeError(f"tableinfos failed for table {table_id}: {body.get('error')}")

    gameserver = data.get("gameserver")
    game_name = data.get("game_name")
    if not gameserver or not game_name:
        raise RuntimeError(
            f"tableinfos for table {table_id} has no gameserver/game_name; "
            f"keys: {sorted(data.keys())}"
        )
    return f"https://boardgamearena.com/{gameserver}/{game_name}?table={table_id}"


def parseActivePlayers(html):
    """Return the BGA ids of every player whose turn it is, as strings.

    In normal turns BGA names one active player. In simultaneous phases (a card
    draft, say) active_player is "0" and the players still to act are listed in
    the game state's "multiactive" array.
    """
    start = html.find('"gamestate":{')
    state = html[start:] if start != -1 else html
    active = re.search(r'"active_player":"(\d+)"', state)
    if active and active.group(1) != "0":
        return [active.group(1)]
    multiactive = re.search(r'"multiactive":\[([^\]]*)\]', state)
    if multiactive:
        return re.findall(r'\d+', multiactive.group(1))
    return []


async def fetchActivePlayers(url):
    """Fetch the ids of the players whose turn it is. None if the page can't be read."""
    try:
        return parseActivePlayers(await _make_request(url))
    except BGALoginRequired:
        logging.error(f"[BGA] {url} needs a BGA login and the bot could not log in")
        return None
    except Exception as e:
        logging.error(f"Error fetching active players: {e}")
        return None


async def checkIfGameEnded(url):
    """Check if a BGA game has ended."""
    try:
        r = await _make_request(url)
        if re.search(r"<title>[^<]*Game has ended", r):
            return True
        return bool(re.search(r"1°", r))
    except Exception as e:
        logging.error(f"Error checking if game ended: {e}")
        return False


async def getGameInfo(url):
    """Get (game name, active player ids) from a BGA game URL.

    Raises BGALoginRequired if BGA wants a login and the bot could not log in.
    """
    try:
        r = await _make_request(url)
        gameName = re.search(r'completesetup\([^,]+,\s*("[^"]+")', r)

        if gameName and '"active_player":' in r:
            gameTitle = gameName.group(1)
            convertedGameTitle = utils.convertHtmlEntitiesToCharacters(gameTitle)
            activePlayers = parseActivePlayers(r)
            logging.info(
                f"Found game title: {convertedGameTitle} \nFound active players: {activePlayers}"
            )
            return convertedGameTitle, activePlayers
        logging.error("Failed to fetch game info - patterns not found in response")
        return None
    except BGALoginRequired:
        raise
    except Exception as e:
        logging.error(f"Error getting game info: {e}")
        return None

async def scrape_aftergame_event(url):
    """Scrape event information from an Aftergame event URL."""
    try:
        r = await _make_request(url)
        soup = BeautifulSoup(r, 'html.parser')
        
        # Find the number of attendees from the HTML
        going_text = None
        going_elements = soup.find_all('p', class_='mantine-Text-root')
        for element in going_elements:
            if 'going' in element.text:
                going_text = element.text.strip()
                break

        going_count = 0
        if going_text:
            # Extract number from text like "9 going"
            try:
                going_count = int(''.join(filter(str.isdigit, going_text)))
            except ValueError:
                logging.warning(f"Could not parse going count from text: {going_text}")
        
        # Find the Remix context script for other event data
        scripts = soup.find_all('script')
        event_data = None
        
        for script in scripts:
            if script.string and 'window.__remixContext' in script.string:
                json_str = script.string.split('window.__remixContext = ')[1].split(';')[0]
                data = json.loads(json_str)
                
                # Debug log the raw data structure
                logging.debug(f"Raw event data: {data}")
                
                try:
                    event_data = data['state']['loaderData']['routes/events.$id']['event']
                except KeyError as e:
                    logging.error(f"Failed to extract event data, missing key: {e}")
                    logging.debug(f"Available keys: {data.keys()}")
                    return None
                break

        if not event_data:
            raise Exception("Could not find event data in page")

        # Extract data with fallbacks for missing fields
        event = {
            'url': url,
            'name': event_data.get('name', 'Unnamed Event'),
            'date': datetime.fromisoformat(event_data.get('startAt', datetime.now().isoformat()).replace('Z', '+00:00')),
            'venue': event_data.get('location', {}).get('name'),
            'address': ', '.join(filter(None, [
                event_data.get('location', {}).get('addressLine1'),
                event_data.get('location', {}).get('addressLine2'),
                event_data.get('location', {}).get('city'),
                event_data.get('location', {}).get('region'),
                event_data.get('location', {}).get('postalCode')
            ])) if event_data.get('location') else None,
            'going_count': going_count,  # Use parsed count from HTML
            'description': event_data.get('description', ''),
            'image_url': event_data.get('imageUrl')
        }
        return event

    except Exception as e:
        logging.error(f"Error scraping Aftergame event {url}: {str(e)}")
        logging.debug("Full error details:", exc_info=True)
        return None
