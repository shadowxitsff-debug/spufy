
# -*- coding: utf-8 -*-
"""
Módulo Scanner para Spufy Database Engine.
Escanea carpetas de música y extrae metadatos usando mutagen.
"""

import hashlib
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, Optional

from .enrichment import TrackEnricher, find_duplicate_track

logger = logging.getLogger(__name__)

SUPPORTED_AUDIO = {'.mp3', '.flac', '.wav'}
COVER_EXTENSIONS = {'.jpg', '.jpeg', '.png'}

# Campos que genera el enriquecimiento. Nunca deben borrarse al reescanear
# porque los tags del archivo no los contienen.
ENRICHMENT_FIELDS = {
    'cover_url', 'cover_source', 'cover_attempted',
    'has_cover', 'has_lyrics',
    'lyrics', 'lyrics_source', 'lyrics_attempted',
    'lyrics_attempted_at', 'lyrics_attempts', 'synced_lyrics',
    'lyrics_confidence', 'lyrics_matched_title', 'lyrics_matched_artist',
    'enriched_at', 'recognized', 'recognition_source',
    'recognition_confidence', 'musicbrainz_id',
    'musicbrainz_release_id', 'acoustid_id', 'fingerprint_hash',
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MusicScanner:
    def __init__(self, repository, enricher: Optional[TrackEnricher] = None):
        # Recibe directamente JSONStorage.
        self.repository = repository
        self.enricher = enricher if enricher is not None else TrackEnricher()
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
                'file_path': str(audio_path.resolve()),
                'cover_path': str(cover_path.resolve()) if cover_path else '',
                'cover_url': '',
                'has_cover': bool(cover_path),
                'lyrics': '',
                'lyrics_source': '',
                'file_size': audio_path.stat().st_size,
                'file_ext': ext,
                'scan_timestamp': utc_now()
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
            'tracks_enriched': 0,
            'tracks_duplicated': 0,
            'errors': 0,
            'duration_seconds': 0,
            'message': ''
        }

        folder = Path(folder_path).expanduser()

        if not folder.exists():
            result['success'] = False
            result['message'] = f"Carpeta no existe: {folder_path}"
            return result

        if not folder.is_dir():
            result['success'] = False
            result['message'] = f"Ruta no es directorio: {folder_path}"
            return result

        existing_tracks = self.repository.get_all_tracks() or {}
        all_folder_tracks = []
        seen_ids = set()

        self.processed_count = 0
        self.errors_count = 0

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

            if track_id in seen_ids:
                continue

            seen_ids.add(track_id)
            existing = existing_tracks.get(track_id)

            if existing:
                # Fusiona los metadatos leídos con los ya almacenados.
                merged = dict(existing)
                changed = False

                for key, value in metadata.items():
                    if key == 'scan_timestamp':
                        continue

                    # Preserva siempre los datos de enriquecimiento ya guardados.
                    if key in ENRICHMENT_FIELDS:
                        continue

                    # La carátula local solo se reemplaza si existe una nueva.
                    if key == 'cover_path' and not value:
                        continue

                    if merged.get(key) != value:
                        merged[key] = value
                        changed = True

                # Completa letra/portada/reconocimiento si faltaban.
                if self.enricher.needs_enrichment(merged):
                    enriched = self.enricher.enrich(merged)
                    if enriched != merged:
                        changed = True
                    merged = enriched
                    result['tracks_enriched'] += 1

                if changed:
                    self.repository.add_track(merged)
                    result['tracks_updated'] += 1
                else:
                    merged['scan_timestamp'] = existing.get('scan_timestamp')

                metadata = merged
            else:
                # Canción nueva: reconocimiento, letra y portada automáticos.
                if self.enricher.enabled:
                    metadata = self.enricher.enrich(metadata)
                    result['tracks_enriched'] += 1

                # Evita registrar dos veces la misma canción con rutas distintas.
                duplicate = find_duplicate_track(metadata, existing_tracks)
                if duplicate is None:
                    duplicate = find_duplicate_track(metadata, all_folder_tracks)

                if duplicate is not None:
                    result['tracks_duplicated'] += 1
                    metadata = duplicate
                else:
                    self.repository.add_track(metadata)
                    existing_tracks[track_id] = metadata
                    result['tracks_added'] += 1

            # Incluye TODAS las canciones, nuevas o existentes.
            all_folder_tracks.append(metadata)
            self.processed_count += 1

        # Las playlists son responsabilidad exclusiva del frontend.
        # El backend no crea, modifica ni almacena playlists.
        self.repository.update_scan_timestamp()

        result['errors'] = max(result['errors'], self.errors_count)
        result['duration_seconds'] = round(time.time() - start_time, 2)
        result['message'] = (
            f"Escaneo completado. "
            f"Encontrados: {result['tracks_found']}, "
            f"Agregados: {result['tracks_added']}, "
            f"Actualizados: {result['tracks_updated']}, "
            f"Enriquecidos: {result['tracks_enriched']}, "
            f"Duplicados omitidos: {result['tracks_duplicated']}, "
            f"Total en carpeta: {len(all_folder_tracks)}, "
            f"Errores: {result['errors']}"
        )

        logger.info(result['message'])
        return result
