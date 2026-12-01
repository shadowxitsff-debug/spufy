# -*- coding: utf-8 -*-
"""
Spufy - Enriquecimiento automático de canciones.

Responsabilidades (sin dependencias pesadas, solo stdlib + mutagen):
  * Normalizar y validar metadatos (título / artista / álbum).
  * Reconocer canciones con metadatos dudosos usando MusicBrainz y,
    opcionalmente, huella acústica Chromaprint + AcoustID.
  * Obtener portadas oficiales (carátula embebida, iTunes, Cover Art Archive)
    y guardarlas en disco. En el JSON solo se guardan rutas y URLs.
  * Obtener letras (LRCLIB, lyrics.ovh y Lyrist) y asociarlas a la canción
    correcta. Si no hay letra, el campo queda vacío.

El módulo es tolerante a fallos: cualquier error de red se registra y se
continúa con el escaneo. No bloquea ni rompe el resto del backend.
"""

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).parent
DEFAULT_COVERS_DIR = DATA_DIR / "covers"

MAX_COVER_BYTES = 6 * 1024 * 1024
MAX_LYRICS_CHARS = 20000
MAX_JSON_BYTES = 2 * 1024 * 1024

MISSING_ARTISTS = {"", "desconocido", "unknown", "artista desconocido", "artista", "varios artistas"}
MISSING_ALBUMS = {"", "sin album", "sin álbum", "unknown", "desconocido", "sin disco"}

_MB_LOCK = threading.Lock()
_MB_LAST_REQUEST = 0.0
_MB_MIN_INTERVAL = 1.05  # MusicBrainz exige <= 1 petición/segundo


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return str(value).strip().lower() not in {"0", "false", "no", "off", ""}


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


HTTP_TIMEOUT = _env_float("PUFY_HTTP_TIMEOUT", 8.0)
USER_AGENT = os.environ.get(
    "PUFY_USER_AGENT",
    "Spufy/1.1 (private music server; +https://spufy.online)",
)
ACOUSTID_KEY = (
    os.environ.get("PUFY_ACOUSTID_KEY")
    or os.environ.get("ACOUSTID_API_KEY")
    or ""
).strip()

# LRCLIB pide un uso respetuoso. Espaciamos las peticiones y usamos timeout.
LRCLIB_BASE = "https://lrclib.net/api"
LRCLIB_TIMEOUT = _env_float("PUFY_LRCLIB_TIMEOUT", HTTP_TIMEOUT)
LRCLIB_MIN_INTERVAL = _env_float("PUFY_LRCLIB_INTERVAL", 1.0)
LRCLIB_USER_AGENT = os.environ.get(
    "PUFY_LRCLIB_USER_AGENT",
    "Spufy/1.1 (private music server; +https://spufy.online)",
)

_LRCLIB_LOCK = threading.Lock()
_LRCLIB_LAST_REQUEST = 0.0

# Tolerancia de duración al comparar resultados (segundos).
LYRICS_MAX_DURATION_DIFF = 10.0

# Una letra demasiado corta suele ser un fragmento o una vista previa.
LYRICS_MIN_PLAIN_CHARS = 120
LYRICS_MIN_SYNCED_CHARS = 200

# Reintentos de letra en pistas ya escaneadas. Las pistas antiguas no tienen
# `lyrics_attempted_at`, así que se reintentan una vez al actualizar. Después
# se espera un tiempo para no golpear las APIs en cada escaneo.
LYRICS_MAX_ATTEMPTS = int(_env_float("PUFY_LYRICS_MAX_ATTEMPTS", 5))
LYRICS_RETRY_SECONDS = _env_float("PUFY_LYRICS_RETRY_SECONDS", 24 * 3600)


# ---------------------------------------------------------------------------
# Utilidades de texto / comparación
# ---------------------------------------------------------------------------

_BRACKETS_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]")
_NOISE_RE = re.compile(
    r"\b(feat|ft|featuring|remaster|remastered|official|video|audio|lyrics?|"
    r"radio edit|edit|version|deluxe|bonus track)\b.*$",
    re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_APOSTROPHE_RE = re.compile(r"[\u2018\u2019\u02bc\u0060\u00b4]")
_DASH_RE = re.compile(r"[\u2010-\u2015\u2212]")


def normalize_text(value: Any) -> str:
    """
    Minúsculas, sin acentos, sin paréntesis ni ruido habitual.

    Además unifica apóstrofos, guiones tipográficos y "&" para que títulos
    como "Don’t Stop Me Now", "Dont Stop Me Now" o "Rock & Roll" coincidan.
    """
    if value is None:
        return ""
    text = str(value)
    text = _APOSTROPHE_RE.sub("'", text)
    text = _DASH_RE.sub("-", text)
    text = text.replace("&", " and ")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower()
    text = _BRACKETS_RE.sub(" ", text)
    text = _NOISE_RE.sub(" ", text)
    text = _NON_ALNUM_RE.sub(" ", text)
    return " ".join(text.split())


def is_unknown_value(value: Any, missing: Iterable[str]) -> bool:
    return normalize_text(value) in {normalize_text(item) for item in missing if item}


def similarity(left: Any, right: Any) -> float:
    a = normalize_text(left)
    b = normalize_text(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return 0.92
    return SequenceMatcher(None, a, b).ratio()


def _safe_float(value: Any) -> float:
    try:
        number = float(value)
        return number if number > 0 else 0.0
    except (TypeError, ValueError):
        return 0.0


def _parse_filename_hints(file_path: Any) -> Tuple[str, str]:
    """Intentar deducir (artista, título) de nombres tipo 'Artista - Título'."""
    if not file_path:
        return "", ""
    stem = Path(str(file_path)).stem
    stem = re.sub(r"^\s*\d{1,3}[\s._-]+", "", stem).strip()
    for separator in (" - ", " – ", " — "):
        if separator in stem:
            artist, title = stem.split(separator, 1)
            return artist.strip(), title.strip()
    return "", stem.strip()


def is_low_confidence(track: Dict[str, Any]) -> bool:
    """True cuando los metadatos no permiten identificar la canción con seguridad."""
    title = str(track.get("title") or "").strip()
    artist = str(track.get("artist") or "").strip()
    album = str(track.get("album") or "").strip()
    if not title:
        return True
    if is_unknown_value(artist, MISSING_ARTISTS):
        return True
    if is_unknown_value(album, MISSING_ALBUMS):
        return True
    return False


def track_signature(track: Dict[str, Any]) -> Optional[Tuple[str, str]]:
    """Firma (artista, título) normalizada, solo si ambos son fiables."""
    title = normalize_text(track.get("title"))
    artist = normalize_text(track.get("artist"))
    if not title or not artist:
        return None
    if is_unknown_value(artist, MISSING_ARTISTS) or is_unknown_value(title, MISSING_ARTISTS):
        return None
    return artist, title


def find_duplicate_track(track: Dict[str, Any], candidates: Any) -> Optional[Dict[str, Any]]:
    """
    Busca una canción ya registrada equivalente a `track`.
    Se apoya primero en MusicBrainz ID y después en artista + título + duración.
    Es deliberadamente conservador para no fusionar versiones distintas.
    """
    if not candidates:
        return None

    values = candidates.values() if isinstance(candidates, dict) else candidates
    track_id = str(track.get("id") or "")
    mbid = str(track.get("musicbrainz_id") or "").strip().lower()
    signature = track_signature(track)
    duration = _safe_float(track.get("duration"))
    file_path = str(track.get("file_path") or "")

    for other in values:
        if not isinstance(other, dict):
            continue
        if str(other.get("id") or "") == track_id:
            continue
        if file_path and str(other.get("file_path") or "") == file_path:
            continue

        other_mbid = str(other.get("musicbrainz_id") or "").strip().lower()
        other_duration = _safe_float(other.get("duration"))

        if mbid and mbid == other_mbid:
            if duration <= 0 or other_duration <= 0:
                return other
            if abs(duration - other_duration) <= 5:
                return other
            continue

        if not signature:
            continue
        if signature != track_signature(other):
            continue
        if duration > 0 and other_duration > 0 and abs(duration - other_duration) <= 3:
            return other

    return None


# ---------------------------------------------------------------------------
# HTTP mínimo (stdlib)
# ---------------------------------------------------------------------------

def _request_bytes(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: Optional[float] = None,
    max_bytes: Optional[int] = None,
    data: Optional[bytes] = None,
    method: Optional[str] = None,
) -> Tuple[Optional[bytes], str]:
    request_headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if headers:
        request_headers.update(headers)

    request = Request(
        url,
        data=data,
        headers=request_headers,
        method=method,
    )

    try:
        with urlopen(request, timeout=timeout or HTTP_TIMEOUT) as response:
            body = response.read(max_bytes + 1) if max_bytes else response.read()
            content_type = response.headers.get("Content-Type", "") or ""
            if max_bytes and body is not None and len(body) > max_bytes:
                logger.info("Respuesta demasiado grande ignorada: %s", url)
                return None, content_type
            return body, content_type
    except HTTPError as exc:
        if exc.code not in (404, 429):
            logger.info("HTTP %s en %s", exc.code, url)
        return None, ""
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        logger.info("Fallo de red en %s: %s", url, exc)
        return None, ""


def _get_json_any(
    url: str,
    timeout: Optional[float] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Any:
    """Descarga y decodifica JSON (objeto o lista). None si falla."""
    body, _ = _request_bytes(
        url,
        headers=headers,
        timeout=timeout,
        max_bytes=MAX_JSON_BYTES,
    )
    if not body:
        return None
    try:
        return json.loads(body.decode("utf-8", errors="replace"))
    except (ValueError, UnicodeDecodeError):
        return None


def _get_json(
    url: str,
    timeout: Optional[float] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Optional[Dict[str, Any]]:
    data = _get_json_any(url, timeout=timeout, headers=headers)
    return data if isinstance(data, dict) else None


def _get_json_list(
    url: str,
    timeout: Optional[float] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Optional[List[Any]]:
    data = _get_json_any(url, timeout=timeout, headers=headers)
    return data if isinstance(data, list) else None


def _post_json(url: str, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    payload = urlencode(fields).encode("utf-8")
    body, _ = _request_bytes(
        url,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        max_bytes=MAX_JSON_BYTES,
        data=payload,
        method="POST",
    )
    if not body:
        return None
    try:
        data = json.loads(body.decode("utf-8", errors="replace"))
        return data if isinstance(data, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def _mb_rate_limit() -> None:
    global _MB_LAST_REQUEST
    with _MB_LOCK:
        now = time.monotonic()
        wait = _MB_MIN_INTERVAL - (now - _MB_LAST_REQUEST)
        if wait > 0:
            time.sleep(wait)
        _MB_LAST_REQUEST = time.monotonic()


# ---------------------------------------------------------------------------
# MusicBrainz
# ---------------------------------------------------------------------------

def _mb_escape(value: str) -> str:
    return str(value).replace("\\", " ").replace('"', " ").strip()


def lookup_musicbrainz(track: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    title = str(track.get("title") or "").strip()
    artist = str(track.get("artist") or "").strip()
    duration = _safe_float(track.get("duration"))

    if not title and not artist:
        return None

    clauses = []
    if title:
        clauses.append('recording:"%s"' % _mb_escape(title))
    if artist and not is_unknown_value(artist, MISSING_ARTISTS):
        clauses.append('artist:"%s"' % _mb_escape(artist))

    if not clauses:
        return None

    url = "https://musicbrainz.org/ws/2/recording/?" + urlencode(
        {"query": " AND ".join(clauses), "fmt": "json", "limit": "5"}
    )

    _mb_rate_limit()
    data = _get_json(url)
    if not data:
        return None

    best = None
    best_confidence = 0.0

    for recording in data.get("recordings") or []:
        candidate_title = str(recording.get("title") or "")
        credits = recording.get("artist-credit") or []
        candidate_artist = ""
        if credits:
            candidate_artist = str(
                credits[0].get("name")
                or (credits[0].get("artist") or {}).get("name")
                or ""
            )

        title_sim = similarity(title, candidate_title) if title else 0.0
        artist_sim = (
            similarity(artist, candidate_artist)
            if artist and not is_unknown_value(artist, MISSING_ARTISTS)
            else 0.0
        )

        provider_score = _safe_float(recording.get("score")) / 100.0
        if is_unknown_value(artist, MISSING_ARTISTS):
            confidence = 0.80 * title_sim + 0.15 * provider_score + 0.05
        else:
            confidence = 0.60 * title_sim + 0.30 * artist_sim + 0.10 * provider_score

        length = _safe_float(recording.get("length"))
        if length and duration:
            difference = abs((length / 1000.0) - duration)
            if difference <= 3:
                confidence += 0.10
            elif difference > 15:
                confidence -= 0.25

        if confidence > best_confidence:
            best_confidence = confidence
            best = (recording, candidate_artist, title_sim, artist_sim)

    if not best:
        return None

    recording, candidate_artist, title_sim, artist_sim = best

    # Umbrales conservadores: mejor no asignar que asignar mal.
    if best_confidence < 0.72:
        return None
    if title and title_sim < 0.55:
        return None
    if artist and not is_unknown_value(artist, MISSING_ARTISTS) and artist_sim < 0.35:
        return None

    releases = recording.get("releases") or []
    release = releases[0] if releases else {}
    date = str(release.get("date") or "")

    return {
        "title": str(recording.get("title") or "").strip(),
        "artist": candidate_artist.strip(),
        "album": str(release.get("title") or "").strip(),
        "release_id": str(release.get("id") or "").strip(),
        "musicbrainz_id": str(recording.get("id") or "").strip(),
        "year": date[:4] if date else "",
        "confidence": round(best_confidence, 3),
    }


# ---------------------------------------------------------------------------
# Huella acústica (Chromaprint) + AcoustID
# ---------------------------------------------------------------------------

def _compute_fingerprint(file_path: Path) -> Optional[Dict[str, Any]]:
    executable = shutil.which("fpcalc")
    if not executable or not file_path.is_file():
        return None

    try:
        completed = subprocess.run(
            [executable, "-json", "-length", "120", str(file_path)],
            capture_output=True,
            text=True,
            timeout=45,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.info("fpcalc no disponible para %s: %s", file_path, exc)
        return None

    if completed.returncode != 0 or not completed.stdout:
        return None

    try:
        data = json.loads(completed.stdout)
    except ValueError:
        return None

    if not data.get("fingerprint") or not data.get("duration"):
        return None

    return {
        "fingerprint": data["fingerprint"],
        "duration": data["duration"],
    }


def lookup_acoustid(fingerprint_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not ACOUSTID_KEY:
        return None

    data = _post_json(
        "https://api.acoustid.org/v2/lookup",
        {
            "client": ACOUSTID_KEY,
            "meta": "recordings releases",
            "duration": int(fingerprint_data.get("duration") or 0),
            "fingerprint": fingerprint_data.get("fingerprint"),
        },
    )
    if not data:
        return None

    best_recording = None
    best_score = 0.0

    for result in data.get("results") or []:
        score = _safe_float(result.get("score"))
        if score < 0.80:
            continue
        for recording in result.get("recordings") or []:
            if score > best_score:
                best_score = score
                best_recording = recording

    if not best_recording:
        return None

    artists = best_recording.get("artists") or []
    artist = str(artists[0].get("name") or "").strip() if artists else ""
    releases = best_recording.get("releases") or []
    release = releases[0] if releases else {}
    date = str(release.get("date") or "")

    return {
        "title": str(best_recording.get("title") or "").strip(),
        "artist": artist,
        "album": str(release.get("title") or "").strip(),
        "release_id": str(release.get("id") or "").strip(),
        "acoustid_id": str(best_recording.get("id") or "").strip(),
        "year": date[:4] if date else "",
        "confidence": round(best_score, 3),
    }


# ---------------------------------------------------------------------------
# Portadas
# ---------------------------------------------------------------------------

def _image_extension(data: bytes, content_type: str = "") -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:2] == b"\xff\xd8":
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"

    mime = (content_type or "").lower()
    if "png" in mime:
        return ".png"
    if "jpeg" in mime or "jpg" in mime:
        return ".jpg"
    if "webp" in mime:
        return ".webp"
    return ""


def _extract_embedded_cover(file_path: Path) -> Optional[Tuple[bytes, str]]:
    """Extrae la carátula incrustada en el archivo de audio, si existe."""
    if not file_path.is_file():
        return None

    try:
        from mutagen import File as MutagenFile

        audio = MutagenFile(file_path)
        if audio is None:
            return None

        pictures = getattr(audio, "pictures", None)
        if pictures:
            picture = pictures[0]
            return bytes(picture.data), str(getattr(picture, "mime", "") or "")

        tags = getattr(audio, "tags", None)
        if not tags:
            return None

        for key in list(tags.keys()):
            if str(key).startswith("APIC"):
                picture = tags[key]
                return bytes(picture.data), str(getattr(picture, "mime", "") or "")

        cover = tags.get("covr")
        if cover:
            return bytes(cover[0]), ""
    except Exception as exc:  # mutagen lanza tipos muy variados
        logger.info("No se pudo extraer carátula de %s: %s", file_path, exc)

    return None


def _save_cover(data: bytes, content_type: str, track_id: str, covers_dir: Path) -> Optional[str]:
    if not data or len(data) < 1024:
        return None
    extension = _image_extension(data, content_type)
    if not extension:
        return None

    covers_dir.mkdir(parents=True, exist_ok=True)
    final_path = covers_dir / ("%s%s" % (track_id, extension))
    temp_path = covers_dir / ("%s%s.tmp" % (track_id, extension))

    try:
        with open(temp_path, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, final_path)
        return str(final_path.resolve())
    except OSError as exc:
        logger.warning("No se pudo guardar portada de %s: %s", track_id, exc)
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
        return None


def lookup_itunes_cover(track: Dict[str, Any]) -> Optional[Dict[str, str]]:
    title = str(track.get("title") or "").strip()
    artist = str(track.get("artist") or "").strip()
    album = str(track.get("album") or "").strip()

    if not title or is_unknown_value(artist, MISSING_ARTISTS):
        return None

    term = " ".join(part for part in (artist, title) if part)
    url = "https://itunes.apple.com/search?" + urlencode(
        {"term": term, "entity": "song", "media": "music", "limit": "5"}
    )
    data = _get_json(url)
    if not data:
        return None

    best_item = None
    best_confidence = 0.0

    for item in data.get("results") or []:
        track_sim = similarity(title, item.get("trackName", ""))
        artist_sim = similarity(artist, item.get("artistName", ""))
        confidence = 0.65 * track_sim + 0.35 * artist_sim
        if album and similarity(album, item.get("collectionName", "")) > 0.7:
            confidence += 0.05
        if confidence > best_confidence:
            best_confidence = confidence
            best_item = item

    if not best_item or best_confidence < 0.72:
        return None

    artwork = (
        best_item.get("artworkUrl100")
        or best_item.get("artworkUrl60")
        or ""
    )
    if not artwork:
        return None

    artwork = artwork.replace("100x100bb", "600x600bb").replace("60x60bb", "600x600bb")
    return {
        "cover_url": artwork,
        "album": str(best_item.get("collectionName") or "").strip(),
        "confidence": str(round(best_confidence, 3)),
    }


def download_cover_image(url: str) -> Optional[Tuple[bytes, str]]:
    if not url:
        return None
    body, content_type = _request_bytes(url, max_bytes=MAX_COVER_BYTES)
    if not body or not _image_extension(body, content_type):
        return None
    return body, content_type


def lookup_cover_art_archive(release_id: str) -> Optional[Tuple[bytes, str]]:
    if not release_id:
        return None
    url = "https://coverartarchive.org/release/%s/front-500" % quote(release_id)
    return download_cover_image(url)


# ---------------------------------------------------------------------------
# Letras
# ---------------------------------------------------------------------------

def _clean_lyrics(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if len(cleaned) < 20:
        return ""
    return cleaned[:MAX_LYRICS_CHARS]


_LRC_META_LINE_RE = re.compile(
    r"^\[(?:ar|al|ti|by|offset|length|re|ve):.*\]$",
    re.IGNORECASE,
)
_LRC_TIMESTAMP_RE = re.compile(
    r"\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]"
)


def _clean_synced_lyrics(text: Any) -> str:
    """Conserva la letra LRC con marcas de tiempo, quitando metadatos."""
    if not isinstance(text, str):
        return ""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(cleaned) < 10:
        return ""
    lines = [
        line for line in cleaned.split("\n")
        if not _LRC_META_LINE_RE.match(line.strip())
    ]
    cleaned = "\n".join(lines).strip()
    if len(cleaned) < 10:
        return ""
    return cleaned[:MAX_LYRICS_CHARS * 2]


def _plain_from_synced(synced: str) -> str:
    """Genera letra plana a partir de LRC quitando las marcas de tiempo."""
    if not synced:
        return ""
    lines = []
    for line in synced.split("\n"):
        plain_line = _LRC_TIMESTAMP_RE.sub("", line).strip()
        if plain_line:
            lines.append(plain_line)
    return _clean_lyrics("\n".join(lines))


def _strict_title_similarity(left: Any, right: Any) -> float:
    """
    Similitud de títulos más estricta que `similarity`.

    Evita que coincidencias parciales débiles ("Love" vs "Love Story")
    se consideren válidas para asignar una letra.
    """
    a = normalize_text(left)
    b = normalize_text(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0

    tokens_a = set(a.split())
    tokens_b = set(b.split())
    if tokens_a == tokens_b:
        return 0.98

    ratio = SequenceMatcher(None, a, b).ratio()
    if tokens_a <= tokens_b or tokens_b <= tokens_a:
        shorter = a if len(tokens_a) <= len(tokens_b) else b
        if len(shorter.split()) >= 2 or len(shorter) >= 10:
            ratio = max(ratio, 0.93)
    return ratio


def _artist_similarity(left: Any, right: Any) -> float:
    """
    Compara artistas permitiendo variantes como "The Weeknd" / "Weeknd" o
    "Luis Fonsi" / "Luis Fonsi, Daddy Yankee", pero sin aceptar nombres
    distintos que solo comparten una palabra corta.
    """
    a = normalize_text(left)
    b = normalize_text(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0

    tokens_a = set(a.split())
    tokens_b = set(b.split())
    if tokens_a <= tokens_b or tokens_b <= tokens_a:
        return 0.95

    ratio = SequenceMatcher(None, a, b).ratio()

    # Comparación compacta para estilizaciones como "P!nk" / "Pink" o
    # "AC/DC" / "ACDC", donde la puntuación no debe impedir la coincidencia.
    compact_a = a.replace(" ", "")
    compact_b = b.replace(" ", "")
    if len(compact_a) >= 4 and len(compact_b) >= 4:
        ratio = max(ratio, SequenceMatcher(None, compact_a, compact_b).ratio())
    return ratio


_VARIANT_PATTERNS = {
    "instrumental": re.compile(r"\b(instrumental|karaoke|backing track|minus one)\b", re.I),
    "live": re.compile(r"\blive\b", re.I),
    "remix": re.compile(r"\b(remix|rmx)\b", re.I),
    "acoustic": re.compile(r"\b(acoustic|unplugged)\b", re.I),
    "demo": re.compile(r"\bdemo\b", re.I),
    "cover": re.compile(r"\bcover\b", re.I),
    "spedup": re.compile(r"\b(sped up|nightcore|8d)\b", re.I),
    "extended": re.compile(r"\bextended\b", re.I),
    "orchestral": re.compile(r"\borchestral\b", re.I),
}


def _variant_tags(value: Any) -> set:
    text = str(value or "")
    return {
        tag for tag, pattern in _VARIANT_PATTERNS.items()
        if pattern.search(text)
    }


def _variants_compatible(track: Dict[str, Any], result: Dict[str, Any]) -> bool:
    """
    Rechaza versiones incompatibles (live, remix, instrumental, etc.).

    Es conservador: si la pista es de estudio y el resultado es una versión
    en directo, no se reutiliza su letra.
    """
    track_tags = _variant_tags(track.get("title"))
    result_tags = _variant_tags(
        result.get("trackName") or result.get("track_name")
    )
    return track_tags == result_tags


def _lrclib_rate_limit() -> None:
    """Espacia las peticiones a LRCLIB (por defecto 1 petición/segundo)."""
    global _LRCLIB_LAST_REQUEST
    with _LRCLIB_LOCK:
        now = time.monotonic()
        wait = LRCLIB_MIN_INTERVAL - (now - _LRCLIB_LAST_REQUEST)
        if wait > 0:
            time.sleep(wait)
        _LRCLIB_LAST_REQUEST = time.monotonic()


def _lrclib_params(
    track: Dict[str, Any],
    include_duration: bool,
    title: Optional[str] = None,
    artist: Optional[str] = None,
) -> Dict[str, str]:
    params = {
        "track_name": str(title if title is not None else track.get("title") or "").strip(),
        "artist_name": str(artist if artist is not None else track.get("artist") or "").strip(),
    }

    album = str(track.get("album") or "").strip()
    if album and not is_unknown_value(album, MISSING_ALBUMS):
        params["album_name"] = album

    duration = _safe_float(track.get("duration"))
    if include_duration and duration > 0:
        params["duration"] = str(int(round(duration)))

    return params


def _lrclib_call(
    endpoint: str,
    params: Dict[str, str],
    expect_list: bool = False,
):
    if not params.get("track_name") or not params.get("artist_name"):
        return None

    _lrclib_rate_limit()
    url = "%s/%s?%s" % (LRCLIB_BASE, endpoint, urlencode(params))
    headers = {"User-Agent": LRCLIB_USER_AGENT}

    if expect_list:
        return _get_json_list(url, timeout=LRCLIB_TIMEOUT, headers=headers)
    return _get_json(url, timeout=LRCLIB_TIMEOUT, headers=headers)


def _lrclib_has_lyrics(item: Dict[str, Any]) -> bool:
    if not isinstance(item, dict) or item.get("instrumental"):
        return False
    plain = _clean_lyrics(item.get("plainLyrics"))
    synced = _clean_synced_lyrics(item.get("syncedLyrics"))
    # Evita fragmentos/vistas previas que no representan la canción completa.
    return (
        len(plain) >= LYRICS_MIN_PLAIN_CHARS
        or len(synced) >= LYRICS_MIN_SYNCED_CHARS
    )


def _lrclib_score(track: Dict[str, Any], item: Dict[str, Any]) -> float:
    """
    Puntúa una coincidencia de LRCLIB. Devuelve 0 si no es fiable.

    Se exige título y artista muy cercanos. La duración es obligatoria
    cuando ambas partes la conocen, salvo que título/artista sean casi
    idénticos.
    """
    if not _lrclib_has_lyrics(item):
        return 0.0
    if not _variants_compatible(track, item):
        return 0.0

    candidate_title = item.get("trackName") or item.get("track_name") or ""
    candidate_artist = item.get("artistName") or item.get("artist_name") or ""
    if not candidate_title or not candidate_artist:
        return 0.0

    title_sim = _strict_title_similarity(track.get("title"), candidate_title)
    artist_sim = _artist_similarity(track.get("artist"), candidate_artist)

    if title_sim < 0.85 or artist_sim < 0.78:
        return 0.0

    track_duration = _safe_float(track.get("duration"))
    candidate_duration = _safe_float(item.get("duration"))
    has_duration = track_duration > 0 and candidate_duration > 0

    duration_score = 0.0
    if has_duration:
        difference = abs(track_duration - candidate_duration)
        if difference > LYRICS_MAX_DURATION_DIFF:
            return 0.0
        # Si el artista no coincide casi exactamente, exigimos duración
        # prácticamente idéntica para no asignar una versión equivocada.
        if artist_sim < 0.90 and difference > 3:
            return 0.0
        duration_score = 1.0 - (difference / LYRICS_MAX_DURATION_DIFF)
    else:
        # Sin duración solo aceptamos coincidencias muy claras.
        if title_sim < 0.95 or artist_sim < 0.88:
            return 0.0

    score = (0.60 * title_sim) + (0.32 * artist_sim)
    score += (0.08 * duration_score) if has_duration else 0.02

    track_album = str(track.get("album") or "").strip()
    candidate_album = item.get("albumName") or item.get("album_name") or ""
    if (
        track_album
        and not is_unknown_value(track_album, MISSING_ALBUMS)
        and candidate_album
        and _strict_title_similarity(track_album, candidate_album) >= 0.80
    ):
        score += 0.02

    score = min(score, 1.0)
    return score if score >= 0.82 else 0.0


def _lrclib_payload(item: Dict[str, Any], score: float) -> Optional[Dict[str, Any]]:
    plain = _clean_lyrics(item.get("plainLyrics"))
    synced = _clean_synced_lyrics(item.get("syncedLyrics"))
    derived = _plain_from_synced(synced)

    # `plainLyrics` manda, salvo que sea un fragmento y el LRC esté completo.
    if not plain:
        lyrics = derived
    elif derived and len(plain) < LYRICS_MIN_PLAIN_CHARS and len(derived) > len(plain):
        lyrics = derived
    else:
        lyrics = plain

    if not lyrics:
        return None
    return {
        "lyrics": lyrics,
        "synced_lyrics": synced,
        "source": "lrclib",
        "confidence": round(score, 3),
        "matched_title": str(item.get("trackName") or item.get("track_name") or ""),
        "matched_artist": str(item.get("artistName") or item.get("artist_name") or ""),
    }


def _lyrics_query_title(title: str) -> str:
    """Título limpio para consultar APIs (sin paréntesis ni sufijos de versión)."""
    text = _BRACKETS_RE.sub(" ", str(title or ""))
    text = _NOISE_RE.sub(" ", text)
    text = re.sub(r"[\s\-–—]+$", " ", text)
    return " ".join(text.split()).strip() or str(title or "").strip()


def _lyrics_query_artist(artist: str) -> str:
    """Artista limpio para consultar APIs (sin 'feat.' ni colaboraciones)."""
    text = _NOISE_RE.sub(" ", str(artist or ""))
    text = re.sub(r"[\s\-–—,&]+$", " ", text)
    return " ".join(text.split()).strip() or str(artist or "").strip()


def _lyrics_query_variants(track: Dict[str, Any]) -> List[Tuple[str, str]]:
    title = str(track.get("title") or "").strip()
    artist = str(track.get("artist") or "").strip()
    clean_title = _lyrics_query_title(title)
    clean_artist = _lyrics_query_artist(artist)

    variants = [(title, artist)]
    for pair in ((clean_title, clean_artist), (clean_title, artist), (title, clean_artist)):
        if pair[0] and pair[1] and pair not in variants:
            variants.append(pair)

    # Como máximo dos variantes para no multiplicar peticiones.
    return variants[:2]


def _lookup_lrclib(track: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Busca primero la coincidencia exacta de LRCLIB y luego en su buscador."""
    title = str(track.get("title") or "").strip()
    artist = str(track.get("artist") or "").strip()
    if not title or is_unknown_value(artist, MISSING_ARTISTS):
        return None

    for query_title, query_artist in _lyrics_query_variants(track):
        # 1) Coincidencia exacta por metadatos (incluye duración si existe).
        try:
            exact = _lrclib_call(
                "get",
                _lrclib_params(
                    track,
                    include_duration=True,
                    title=query_title,
                    artist=query_artist,
                ),
            )
        except Exception as exc:
            logger.info("LRCLIB get falló para %s: %s", track.get("id"), exc)
            exact = None

        if isinstance(exact, dict):
            score = _lrclib_score(track, exact)
            if score > 0:
                payload = _lrclib_payload(exact, score)
                if payload:
                    return payload

        # 2) Búsqueda y selección de la mejor coincidencia verificada.
        try:
            results = _lrclib_call(
                "search",
                _lrclib_params(
                    track,
                    include_duration=False,
                    title=query_title,
                    artist=query_artist,
                ),
                expect_list=True,
            )
        except Exception as exc:
            logger.info("LRCLIB search falló para %s: %s", track.get("id"), exc)
            results = None

        best_item = None
        best_score = 0.0
        for item in (results or [])[:20]:
            if not isinstance(item, dict):
                continue
            score = _lrclib_score(track, item)
            if score > best_score:
                best_score = score
                best_item = item

        if best_item is not None:
            payload = _lrclib_payload(best_item, best_score)
            if payload:
                return payload

    return None


def _lookup_lyrics_ovh(track: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    title = str(track.get("title") or "").strip()
    artist = str(track.get("artist") or "").strip()
    if not title or is_unknown_value(artist, MISSING_ARTISTS):
        return None

    for candidate_title, candidate_artist in _lyrics_query_variants(track):
        data = _get_json(
            "https://api.lyrics.ovh/v1/%s/%s"
            % (quote(candidate_artist, safe=""), quote(candidate_title, safe=""))
        )
        if data:
            lyrics = _clean_lyrics(data.get("lyrics"))
            if lyrics:
                return {
                    "lyrics": lyrics,
                    "synced_lyrics": "",
                    "source": "lyrics.ovh",
                    "confidence": 0.7,
                }
    return None


def _lookup_lyrist(track: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    title = str(track.get("title") or "").strip()
    artist = str(track.get("artist") or "").strip()
    if not title or is_unknown_value(artist, MISSING_ARTISTS):
        return None

    for candidate_title, candidate_artist in _lyrics_query_variants(track):
        data = _get_json(
            "https://lyrist.vercel.app/api/%s/%s"
            % (quote(candidate_title, safe=""), quote(candidate_artist, safe=""))
        )
        if data:
            lyrics = _clean_lyrics(data.get("lyrics"))
            if lyrics:
                return {
                    "lyrics": lyrics,
                    "synced_lyrics": "",
                    "source": "lyrist",
                    "confidence": 0.65,
                }
    return None


def lookup_lyrics_detailed(track: Dict[str, Any]) -> Dict[str, Any]:
    """
    Devuelve letra, fuente y letra sincronizada.

    Orden: LRCLIB (exacta → búsqueda) → lyrics.ovh → Lyrist.
    Si ninguna fuente es fiable, devuelve campos vacíos. Nunca inventa.
    """
    empty = {
        "lyrics": "",
        "synced_lyrics": "",
        "source": "",
        "confidence": 0.0,
    }

    title = str(track.get("title") or "").strip()
    artist = str(track.get("artist") or "").strip()
    if not title or is_unknown_value(artist, MISSING_ARTISTS):
        return empty

    providers = (
        ("lrclib", _lookup_lrclib),
        ("lyrics.ovh", _lookup_lyrics_ovh),
        ("lyrist", _lookup_lyrist),
    )

    for name, provider in providers:
        try:
            result = provider(track)
        except Exception as exc:
            logger.info("Proveedor de letras %s falló para %s: %s", name, track.get("id"), exc)
            result = None

        if result and str(result.get("lyrics") or "").strip():
            logger.info(
                "Letra encontrada en %s para %s - %s",
                name,
                artist,
                title,
            )
            return result

    return empty


def lookup_lyrics(track: Dict[str, Any]) -> Tuple[str, str]:
    """
    Compatibilidad: devuelve (letra, fuente).

    Usa `lookup_lyrics_detailed` internamente para conservar synced_lyrics
    en el flujo de enriquecimiento.
    """
    result = lookup_lyrics_detailed(track)
    return (
        str(result.get("lyrics") or ""),
        str(result.get("source") or ""),
    )


# ---------------------------------------------------------------------------
# Enricher principal
# ---------------------------------------------------------------------------

def _lyrics_retry_allowed(track: Dict[str, Any]) -> bool:
    """
    Decide si merece la pena reintentar la letra de una pista ya escaneada.

    Las pistas escaneadas con versiones anteriores no guardan
    `lyrics_attempted_at`, por lo que se reintentan una vez. A partir de ahí
    se aplica un enfriamiento configurable con `PUFY_LYRICS_RETRY_SECONDS`.
    """
    if not track.get("lyrics_attempted"):
        return True

    attempts = int(_safe_float(track.get("lyrics_attempts")))
    if attempts >= LYRICS_MAX_ATTEMPTS:
        return False

    attempted_at = str(track.get("lyrics_attempted_at") or "").strip()
    if not attempted_at:
        # Intento antiguo, anterior a guardar la fecha: reintentar.
        return True

    try:
        when = datetime.fromisoformat(attempted_at.replace("Z", "+00:00"))
    except ValueError:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)

    elapsed = (datetime.now(timezone.utc) - when).total_seconds()
    return elapsed >= LYRICS_RETRY_SECONDS


class TrackEnricher:
    """Orquesta reconocimiento, portada y letra para una pista."""

    def __init__(self, covers_dir: Optional[Path] = None):
        self.covers_dir = Path(covers_dir) if covers_dir else Path(
            os.environ.get("PUFY_COVERS_DIR", str(DEFAULT_COVERS_DIR))
        )
        self.enabled = _env_bool("PUFY_ENRICH_ON_SCAN", True)
        self.lyrics_enabled = _env_bool("PUFY_LYRICS_ENABLED", True)
        self.covers_enabled = _env_bool("PUFY_COVERS_ENABLED", True)
        self.mb_always = _env_bool("PUFY_MB_ALWAYS", False)

    # ------------------------------------------------------------------
    # Estado
    # ------------------------------------------------------------------

    @staticmethod
    def has_real_cover(track: Dict[str, Any]) -> bool:
        cover_path = str(track.get("cover_path") or "").strip()
        return bool(cover_path) and Path(cover_path).is_file()

    @classmethod
    def has_any_cover(cls, track: Dict[str, Any]) -> bool:
        return cls.has_real_cover(track) or bool(str(track.get("cover_url") or "").strip())

    def needs_enrichment(self, track: Dict[str, Any]) -> bool:
        if not self.enabled:
            return False
        if not str(track.get("enriched_at") or "").strip():
            return True
        if (
            self.lyrics_enabled
            and not str(track.get("lyrics") or "").strip()
            and _lyrics_retry_allowed(track)
        ):
            return True
        if (
            self.covers_enabled
            and not self.has_any_cover(track)
            and not track.get("cover_attempted")
        ):
            return True
        return False

    # ------------------------------------------------------------------
    # Reconocimiento
    # ------------------------------------------------------------------

    def _apply_metadata(self, target: Dict[str, Any], source: Dict[str, Any], origin: str) -> None:
        candidate_title = str(source.get("title") or "").strip()
        candidate_artist = str(source.get("artist") or "").strip()
        candidate_album = str(source.get("album") or "").strip()

        if candidate_title:
            if (
                is_unknown_value(target.get("title"), MISSING_ARTISTS)
                or similarity(target.get("title"), candidate_title) >= 0.60
            ):
                target["title"] = candidate_title

        if candidate_artist:
            if (
                is_unknown_value(target.get("artist"), MISSING_ARTISTS)
                or similarity(target.get("artist"), candidate_artist) >= 0.50
            ):
                target["artist"] = candidate_artist

        if candidate_album:
            if (
                is_unknown_value(target.get("album"), MISSING_ALBUMS)
                or similarity(target.get("album"), candidate_album) >= 0.50
            ):
                target["album"] = candidate_album

        if source.get("year") and not str(target.get("year") or "").strip():
            target["year"] = str(source["year"])

        if source.get("musicbrainz_id"):
            target["musicbrainz_id"] = source["musicbrainz_id"]
        if source.get("release_id"):
            target["musicbrainz_release_id"] = source["release_id"]
        if source.get("acoustid_id"):
            target["acoustid_id"] = source["acoustid_id"]
        if source.get("confidence") is not None:
            target["recognition_confidence"] = source["confidence"]
        target["recognition_source"] = origin

    def _fill_from_filename(self, track: Dict[str, Any]) -> None:
        artist_hint, title_hint = _parse_filename_hints(track.get("file_path"))
        if title_hint and is_unknown_value(track.get("title"), MISSING_ARTISTS):
            track["title"] = title_hint
        if artist_hint and is_unknown_value(track.get("artist"), MISSING_ARTISTS):
            track["artist"] = artist_hint

    def recognize(self, track: Dict[str, Any]) -> Dict[str, Any]:
        """Completa título/artista/álbum con la mejor fuente disponible."""
        if not is_unknown_value(track.get("artist"), MISSING_ARTISTS) and not is_low_confidence(track):
            track.setdefault("recognition_source", "tags")
            return track

        self._fill_from_filename(track)

        should_query = self.mb_always or is_low_confidence(track)
        if not should_query:
            track.setdefault("recognition_source", "tags")
            return track

        try:
            match = lookup_musicbrainz(track)
        except Exception as exc:
            logger.warning("MusicBrainz falló para %s: %s", track.get("id"), exc)
            match = None

        if match:
            self._apply_metadata(track, match, "musicbrainz")

        if is_low_confidence(track) and ACOUSTID_KEY:
            fingerprint_data = _compute_fingerprint(Path(str(track.get("file_path") or "")))
            if fingerprint_data:
                track["fingerprint_hash"] = hashlib.sha256(
                    str(fingerprint_data["fingerprint"]).encode("utf-8")
                ).hexdigest()
                try:
                    acoustid_match = lookup_acoustid(fingerprint_data)
                except Exception as exc:
                    logger.warning("AcoustID falló para %s: %s", track.get("id"), exc)
                    acoustid_match = None
                if acoustid_match:
                    self._apply_metadata(track, acoustid_match, "acoustid")

        track.setdefault("recognition_source", "tags")
        return track

    # ------------------------------------------------------------------
    # Portada
    # ------------------------------------------------------------------

    def ensure_cover(self, track: Dict[str, Any]) -> None:
        if not self.covers_enabled or self.has_real_cover(track):
            return

        track_id = str(track.get("id") or "track")
        audio_path = Path(str(track.get("file_path") or ""))

        # 1) Carátula incrustada en el propio archivo (la más fiable).
        embedded = _extract_embedded_cover(audio_path)
        if embedded:
            data, content_type = embedded
            saved = _save_cover(data, content_type, track_id, self.covers_dir)
            if saved:
                track["cover_path"] = saved
                track["cover_source"] = "embedded"
                return

        # 2) iTunes (rápido, sin clave) y Cover Art Archive (si hubo match).
        cover_url = ""
        try:
            itunes = lookup_itunes_cover(track)
        except Exception as exc:
            logger.info("iTunes falló para %s: %s", track_id, exc)
            itunes = None

        if itunes:
            cover_url = itunes.get("cover_url", "")
            if not str(track.get("album") or "").strip() and itunes.get("album"):
                track["album"] = itunes["album"]

        downloaded = None
        if cover_url:
            downloaded = download_cover_image(cover_url)
        if not downloaded:
            release_id = str(track.get("musicbrainz_release_id") or "").strip()
            if release_id:
                try:
                    downloaded = lookup_cover_art_archive(release_id)
                except Exception as exc:
                    logger.info("Cover Art Archive falló para %s: %s", track_id, exc)
                    downloaded = None

        if downloaded:
            data, content_type = downloaded
            saved = _save_cover(data, content_type, track_id, self.covers_dir)
            if saved:
                track["cover_path"] = saved
                track["cover_source"] = "iTunes" if cover_url else "Cover Art Archive"

        if cover_url:
            track["cover_url"] = cover_url

    # ------------------------------------------------------------------
    # Letra
    # ------------------------------------------------------------------

    def ensure_lyrics(self, track: Dict[str, Any]) -> None:
        if not self.lyrics_enabled:
            return

        # Jamás sobrescribimos una letra ya guardada con una respuesta vacía.
        if str(track.get("lyrics") or "").strip():
            return

        try:
            result = lookup_lyrics_detailed(track)
        except Exception as exc:
            logger.info("Búsqueda de letra falló para %s: %s", track.get("id"), exc)
            result = {}

        lyrics = _clean_lyrics(result.get("lyrics"))
        synced = _clean_synced_lyrics(result.get("synced_lyrics"))
        source = str(result.get("source") or "")

        if lyrics:
            track["lyrics"] = lyrics
            track["lyrics_source"] = source
            if result.get("confidence") is not None:
                track["lyrics_confidence"] = result["confidence"]
            if result.get("matched_title"):
                track["lyrics_matched_title"] = result["matched_title"]
            if result.get("matched_artist"):
                track["lyrics_matched_artist"] = result["matched_artist"]
        else:
            # Campo vacío si no hay letra: nunca inventar contenido.
            track["lyrics"] = ""
            track["lyrics_source"] = ""
            logger.info(
                "Sin letra para %s - %s (id=%s)",
                track.get("artist") or "?",
                track.get("title") or "?",
                track.get("id"),
            )

        if synced:
            track["synced_lyrics"] = synced
        elif "synced_lyrics" not in track:
            track["synced_lyrics"] = ""

        track["lyrics_attempted"] = True
        track["lyrics_attempted_at"] = utc_now()
        track["lyrics_attempts"] = int(_safe_float(track.get("lyrics_attempts"))) + 1

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------

    def enrich(self, track: Dict[str, Any]) -> Dict[str, Any]:
        """Devuelve una copia enriquecida de la pista. No lanza excepciones."""
        result = dict(track)

        try:
            self.recognize(result)
        except Exception as exc:
            logger.warning("Reconocimiento falló para %s: %s", result.get("id"), exc)

        try:
            self.ensure_cover(result)
        except Exception as exc:
            logger.warning("Portada falló para %s: %s", result.get("id"), exc)

        if self.covers_enabled:
            result["cover_attempted"] = True

        try:
            self.ensure_lyrics(result)
        except Exception as exc:
            logger.warning("Letra falló para %s: %s", result.get("id"), exc)

        result["has_cover"] = self.has_any_cover(result)
        result["recognized"] = not is_low_confidence(result)
        result["enriched_at"] = utc_now()
        return result
