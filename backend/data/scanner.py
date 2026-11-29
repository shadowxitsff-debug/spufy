
# -*- coding: utf-8 -*-
"""
Módulo Scanner para Spufy Database Engine
Escanea carpetas de música y extrae metadatos usando mutagen.
"""

import hashlib
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional

logger = logging.getLogger(__name__)

SUPPORTED_AUDIO = {'.mp3', '.flac', '.wav'}
COVER_EXTENSIONS = {'.jpg', '.jpeg', '.png'}


class MusicScanner:
    def __init__(self, repository):
        # Recibe directamente JSONStorage
        self.repository = repository
        self.processed_count = 0
        self.errors_count = 0

    def generate_track_id(self, file_path: Path) -> str:
        """Genera un ID estable basado en la ruta del archivo."""
        normalized = str(file_path.resolve()).lower()
        digest = hashlib.sha256(normalized.encode('utf-8')).hexdigest()[:16]
        return f"track_{digest}"

    def extract_metadata(self, audio_path: Path) -> Optional[Dict[str, Any]]:
        ext = audio_path.suffix.lower()

        if ext not in SUPPORTED_AUDIO:
            return None

        try:
            from mutagen import File

            audio_file = File(audio_path)

            if audio_file is None:
                logger.warning("No se pudo leer: %s", audio_path)
                return None

            title = self._get_metadata(audio_file, 'title') or audio_path.stem
            artist = self._get_metadata(audio_file, 'artist') or 'Desconocido'
            album = self._get_metadata(audio_file, 'album') or 'Sin álbum'
            genre = self._get_metadata(audio_file, 'genre') or 'Sin género'
            year = self._get_metadata(audio_file, 'date') or ''

            duration = 0.0
            if audio_file.info and hasattr(audio_file.info, 'length'):
                duration = float(audio_file.info.length)

            cover_path = self._find_cover_file(audio_path)

            return {
                'id': self.generate_track_id(audio_path),
                'title': str(title),
                'artist': str(artist),
                'album': str(album),
                'duration': round(duration, 2),
                'genre': str(genre),
                'year': str(year),
                'file_path': str(audio_path),
                'cover_path': str(cover_path) if cover_path else '',
                'file_size': audio_path.stat().st_size,
                'file_ext': ext,
                'scan_timestamp': datetime.utcnow().isoformat()
            }

        except Exception as e:
            logger.error("Error extrayendo metadata de %s: %s", audio_path, e)
            self.errors_count += 1
            return None

    def _get_metadata(self, audio_file, key: str) -> Any:
        mapping = {
            'title': ['title', 'TIT2', 'song'],
            'artist': ['artist', 'TPE1', 'author'],
            'album': ['album', 'TALB'],
            'genre': ['genre', 'TCON'],
            'date': ['date', 'TDRC', 'year', 'TYER']
        }

        for metadata_key in mapping.get(key, [key]):
            try:
                value = audio_file.get(metadata_key)

                if value:
                    if isinstance(value, (list, tuple)):
                        value = value[0]

                    return str(value)

            except (AttributeError, TypeError):
                continue

        return None

    def _find_cover_file(self, audio_path: Path) -> Optional[Path]:
        common_names = [
            'cover.jpg', 'cover.jpeg', 'cover.png',
            'folder.jpg', 'folder.jpeg', 'folder.png',
            'albumart.jpg', 'albumart_small.jpg',
            'front.jpg', 'front.png'
        ]

        parent = audio_path.parent

        for name in common_names:
            cover = parent / name
            if cover.is_file():
                return cover

        for ext in COVER_EXTENSIONS:
            for cover in parent.glob(f'*{ext}'):
                if cover.is_file():
                    return cover

        return None

    def scan_folder(self, folder_path: str) -> Dict[str, Any]:
        start_time = time.time()

        result = {
            'success': True,
            'tracks_found': 0,
            'tracks_added': 0,
            'tracks_updated': 0,
            'errors': 0,
            'duration_seconds': 0,
            'message': ''
        }

        folder = Path(folder_path)

        if not folder.exists():
            result['success'] = False
            result['message'] = f"Carpeta no existe: {folder_path}"
            return result

        if not folder.is_dir():
            result['success'] = False
            result['message'] = f"Ruta no es directorio: {folder_path}"
            return result

        # JSONStorage se utiliza directamente.
        existing_tracks = self.repository.get_all_tracks()
        tracks_added = []

        for audio_file in folder.rglob('*'):
            if not audio_file.is_file():
                continue

            if audio_file.name.startswith('.'):
                continue

            if audio_file.suffix.lower() not in SUPPORTED_AUDIO:
                continue

            result['tracks_found'] += 1

            metadata = self.extract_metadata(audio_file)

            if metadata is None:
                result['errors'] += 1
                continue

            track_id = metadata['id']
            existing = existing_tracks.get(track_id)

            if existing:
                if (
                    existing.get('file_size') != metadata.get('file_size')
                    or existing.get('file_path') != metadata.get('file_path')
                ):
                    self.repository.add_track(metadata)
                    result['tracks_updated'] += 1
            else:
                self.repository.add_track(metadata)
                result['tracks_added'] += 1
                tracks_added.append(metadata)

        if tracks_added:
            self._create_default_playlist(tracks_added, folder)

        self.repository.update_scan_timestamp()

        result['duration_seconds'] = round(time.time() - start_time, 2)
        result['message'] = (
            f"Escaneo completado. "
            f"Encontrados: {result['tracks_found']}, "
            f"Agregados: {result['tracks_added']}, "
            f"Actualizados: {result['tracks_updated']}"
        )

        return result

    def _create_default_playlist(self, tracks: List[Dict[str, Any]], folder: Path):
        from .repository import generate_uuid

        playlist_id = generate_uuid()

        playlist = {
            'id': playlist_id,
            'title': folder.name,
            'description': f'Playlist creada automáticamente desde {folder.name}',
            'cover_path': '',
            'tracks': [track['id'] for track in tracks],
            'created_at': datetime.utcnow().isoformat(),
            'scan_folder': str(folder)
        }

        self.repository.add_playlist(playlist)

        logger.info(
            "Playlist creada: %s con %s tracks",
            playlist_id,
            len(tracks)
        )


def generate_uuid() -> str:
    import uuid
    return str(uuid.uuid4())
