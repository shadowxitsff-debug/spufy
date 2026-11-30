# -*- coding: utf-8 -*-
"""
Spufy - Enriquecimiento automático de canciones.

Responsabilidades (sin dependencias pesadas, solo stdlib + mutagen):
  * Normalizar y validar metadatos (título / artista / álbum).
  * Reconocer canciones con metadatos dudosos usando MusicBrainz y,
    opcionalmente, huella acústica Chromaprint + AcoustID.
  * Obtener portadas oficiales (carátula embebida, iTunes, Cover Art Archive)
    y guardarlas en disco. En el JSON solo se guardan rutas y URLs.
  * Obtener letras (lyrics.ovh y Lyrist como respaldo) y asociarlas a la
    canción correcta. Si no hay letra, el campo queda vacío.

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


def normalize_text(value: Any) -> str:
    """Minúsculas, sin acentos, sin paréntesis ni ruido habitual."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKD", str(value))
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


def _get_json(url: str, timeout: Optional[float] = None) -> Optional[Dict[str, Any]]:
    body, _ = _request_bytes(url, timeout=timeout, max_bytes=MAX_JSON_BYTES)
    if not body:
        return None
    try:
        data = json.loads(body.decode("utf-8", errors="replace"))
        return data if isinstance(data, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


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


def _lyrics_query_title(title: str) -> str:
    without_brackets = _BRACKETS_RE.sub(" ", title)
    return " ".join(without_brackets.split()).strip() or title.strip()


def lookup_lyrics(track: Dict[str, Any]) -> Tuple[str, str]:
    """
    Devuelve (letra, fuente). Si no se encuentra, devuelve dos cadenas vacías.
    Nunca inventa contenido.
    """
    title = str(track.get("title") or "").strip()
    artist = str(track.get("artist") or "").strip()

    if not title or is_unknown_value(artist, MISSING_ARTISTS):
        return "", ""

    for candidate_title in (title, _lyrics_query_title(title)):
        if not candidate_title:
            continue

        data = _get_json(
            "https://api.lyrics.ovh/v1/%s/%s"
            % (quote(artist, safe=""), quote(candidate_title, safe=""))
        )
        if data:
            lyrics = _clean_lyrics(data.get("lyrics"))
            if lyrics:
                return lyrics, "lyrics.ovh"

    data = _get_json(
        "https://lyrist.vercel.app/api/%s/%s"
        % (quote(_lyrics_query_title(title), safe=""), quote(artist, safe=""))
    )
    if data:
        lyrics = _clean_lyrics(data.get("lyrics"))
        if lyrics:
            return lyrics, "lyrist"

    return "", ""


# ---------------------------------------------------------------------------
# Enricher principal
# ---------------------------------------------------------------------------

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
            and not track.get("lyrics_attempted")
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
        if str(track.get("lyrics") or "").strip():
            return

        try:
            lyrics, source = lookup_lyrics(track)
        except Exception as exc:
            logger.info("Búsqueda de letra falló para %s: %s", track.get("id"), exc)
            lyrics, source = "", ""

        # Campo vacío si no hay letra: nunca inventar contenido.
        track["lyrics"] = lyrics
        track["lyrics_source"] = source
        track["lyrics_attempted"] = True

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
