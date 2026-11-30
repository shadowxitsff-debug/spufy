
# -*- coding: utf-8 -*-
"""
Módulo Repository/Adapter para Spufy Database Engine.
Almacenamiento JSON con escrituras atómicas y backups rotativos.
"""

import json
import os
import shutil
import threading
import logging

from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).parent
BACKUP_DIR = DATA_DIR.parent / "backups"

TRKKS_FILE = DATA_DIR / "tracks.json"
PLAYLISTS_FILE = DATA_DIR / "playlists.json"
STATS_FILE = DATA_DIR / "stats.json"

MAX_BACKUPS = 3


def utc_now():
    return datetime.now(timezone.utc).isoformat()


class JSONStorage:

    def __init__(self, data_dir: Path = None, backup_dir: Path = None):
        self.data_dir = Path(data_dir) if data_dir else DATA_DIR
        self.backup_dir = Path(backup_dir) if backup_dir else BACKUP_DIR

        self.tracks_file = self.data_dir / "tracks.json"
        self.playlists_file = self.data_dir / "playlists.json"
        self.stats_file = self.data_dir / "stats.json"

        self._lock = threading.RLock()

        self._tracks_index = {}
        self._playlists_index = {}
        self._stats = {}

        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.backup_dir.mkdir(parents=True, exist_ok=True)

        self._load_all()

    def _load_json(self, filepath: Path, default):
        if not filepath.exists():
            return default

        try:
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)

            return data

        except (json.JSONDecodeError, OSError) as e:
            logger.error("Error leyendo %s: %s", filepath, e)
            return default

    def _load_all(self):
        with self._lock:
            tracks = self._load_json(self.tracks_file, {})
            playlists = self._load_json(self.playlists_file, {})
            stats = self._load_json(
                self.stats_file,
                {"playlist_access": {}, "scan_timestamp": None}
            )

            self._tracks_index = tracks if isinstance(tracks, dict) else {}
            self._playlists_index = playlists if isinstance(playlists, dict) else {}
            self._stats = stats if isinstance(stats, dict) else {
                "playlist_access": {},
                "scan_timestamp": None
            }

            logger.info(
                "Spufy DB cargada: %s canciones, %s playlists",
                len(self._tracks_index),
                len(self._playlists_index)
            )

    def _atomic_write(self, filepath: Path, data: Any) -> bool:
        temp_path = filepath.with_suffix(".tmp")
        backup_path = filepath.with_suffix(".bak")

        try:
            filepath.parent.mkdir(parents=True, exist_ok=True)

            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())

            if filepath.exists():
                self._rotate_backup(filepath)

                if backup_path.exists():
                    backup_path.unlink()

                shutil.copy2(filepath, backup_path)

            os.replace(temp_path, filepath)
            return True

        except Exception as e:
            logger.error("Error escribiendo %s: %s", filepath, e)

            if temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass

            return False

    def _rotate_backup(self, filepath: Path):
        oldest = filepath.with_suffix(f".bak.{MAX_BACKUPS}")

        if oldest.exists():
            oldest.unlink()

        for i in range(MAX_BACKUPS - 1, 0, -1):
            old = filepath.with_suffix(f".bak.{i}")
            new = filepath.with_suffix(f".bak.{i + 1}")

            if old.exists():
                old.replace(new)

        current = filepath.with_suffix(".bak")

        if current.exists():
            current.replace(filepath.with_suffix(".bak.1"))

    # TRACKS

    def get_track(self, track_id: str):
        with self._lock:
            return self._tracks_index.get(track_id)

    def get_all_tracks(self):
        with self._lock:
            return dict(self._tracks_index)

    def add_track(self, track: Dict[str, Any]) -> bool:
        track_id = track.get("id")

        if not track_id:
            return False

        with self._lock:
            self._tracks_index[track_id] = track
            return self._atomic_write(
                self.tracks_file,
                self._tracks_index
            )

    def search_tracks(self, query: str):
        query = query.lower()
        results = []

        with self._lock:
            for track in self._tracks_index.values():
                title = str(track.get("title", "")).lower()
                artist = str(track.get("artist", "")).lower()
                album = str(track.get("album", "")).lower()

                if query in title or query in artist or query in album:
                    results.append(track)

        return results

    # PLAYLISTS

    def get_playlist(self, playlist_id: str):
        with self._lock:
            return self._playlists_index.get(playlist_id)

    def get_all_playlists(self):
        with self._lock:
            access = self._stats.get("playlist_access", {})

            return dict(sorted(
                self._playlists_index.items(),
                key=lambda item: access.get(item[0], 0),
                reverse=True
            ))

    def add_playlist(self, playlist: Dict[str, Any]) -> bool:
        playlist_id = playlist.get("id")

        if not playlist_id:
            return False

        with self._lock:
            self._playlists_index[playlist_id] = playlist
            return self._atomic_write(
                self.playlists_file,
                self._playlists_index
            )

    def update_playlist(self, playlist_id: str, playlist: Dict[str, Any]):
        with self._lock:
            if playlist_id not in self._playlists_index:
                return False

            self._playlists_index[playlist_id] = playlist

            return self._atomic_write(
                self.playlists_file,
                self._playlists_index
            )

    def record_playlist_access(self, playlist_id: str):
        with self._lock:
            access = self._stats.setdefault("playlist_access", {})
            access[playlist_id] = access.get(playlist_id, 0) + 1

            return self._atomic_write(self.stats_file, self._stats)

    # STATS

    def get_stats(self):
        with self._lock:
            return dict(self._stats)

    def update_scan_timestamp(self, timestamp: str = None):
        with self._lock:
            self._stats["scan_timestamp"] = timestamp or utc_now()
            return self._atomic_write(self.stats_file, self._stats)


class SpufyRepository:

    def __init__(self, data_dir: Path = None, backup_dir: Path = None):
        self.storage = JSONStorage(data_dir, backup_dir)

    def get_track_by_id(self, track_id: str):
        return self.storage.get_track(track_id)

    def get_playlist_by_id(self, playlist_id: str):
        return self.storage.get_playlist(playlist_id)

    def get_all_tracks(self):
        return self.storage.get_all_tracks()

    def get_all_playlists(self):
        return self.storage.get_all_playlists()

    def get_home_playlists(self, limit: int = 10):
        playlists = []
        all_playlists = self.storage.get_all_playlists()
        access = self.storage.get_stats().get("playlist_access", {})

        for playlist_id, data in all_playlists.items():
            track_ids = data.get("tracks", [])
            first_track = (
                self.storage.get_track(track_ids[0])
                if track_ids else None
            )

            playlists.append({
                "id": playlist_id,
                "title": data.get("title"),
                "description": data.get("description", ""),
                "cover_path": data.get("cover_path", ""),
                "track_count": len(track_ids),
                "access_count": access.get(playlist_id, 0),
                "first_track": first_track
            })

        return playlists[:limit]

    def stream_audio_segment(
        self,
        track_id: str,
        start_byte: int,
        end_byte: int
    ):
        track = self.storage.get_track(track_id)

        if not track:
            return None, None, 0

        audio_path = Path(track.get("file_path", ""))

        if not audio_path.is_file():
            return None, None, 0

        ext = audio_path.suffix.lower()

        content_types = {
            ".mp3": "audio/mpeg",
            ".flac": "audio/flac",
            ".wav": "audio/wav"
        }

        total_size = audio_path.stat().st_size

        with open(audio_path, "rb") as f:
            f.seek(start_byte)
            data = f.read(max(0, end_byte - start_byte + 1))

        return (
            data,
            content_types.get(ext, "application/octet-stream"),
            total_size
        )

    def get_cover_image(self, track_id: str):
        track = self.storage.get_track(track_id)

        if not track:
            return None, None

        cover_path = Path(track.get("cover_path", ""))

        if not cover_path.is_file():
            return None, None

        with open(cover_path, "rb") as f:
            data = f.read()

        content_types = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png"
        }

        return data, content_types.get(
            cover_path.suffix.lower(),
            "application/octet-stream"
        )

    def scan_music_folder(self, folder_path: str):
        from .scanner import MusicScanner

        scanner = MusicScanner(self.storage)
        return scanner.scan_folder(folder_path)

    def shutdown(self):
        with self.storage._lock:
            self.storage._atomic_write(
                self.storage.tracks_file,
                self.storage._tracks_index
            )
            self.storage._atomic_write(
                self.storage.playlists_file,
                self.storage._playlists_index
            )
            self.storage._atomic_write(
                self.storage.stats_file,
                self.storage._stats
            )


_repository_instance = None
_repository_lock = threading.Lock()


def get_repository():
    global _repository_instance

    with _repository_lock:
        if _repository_instance is None:
            _repository_instance = SpufyRepository()

        return _repository_instance
