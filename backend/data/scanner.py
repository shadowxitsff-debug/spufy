# -*- coding: utf-8 -*-
"""
Módulo Scanner para Spufy Database Engine
Escanea carpetas de música y extrae metadatos usando mutagen
"""

import os
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional
import logging

logger = logging.getLogger(__name__)

# Extensiones de audio soportadas
SUPPORTED_AUDIO = {'.mp3', '.flac', '.wav'}

# Extensiones de portada
COVER_EXTENSIONS = {'.jpg', '.jpeg', '.png'}


class MusicScanner:
    """
    Scanner de música que:
    - Recorre directorios recursivamente
    - Extrae metadatos usando mutagen (muy ligero)
    - Genera IDs únicos
    - Actualiza repositorio
    """
    
    def __init__(self, repository):
        self.repository = repository
        self.processed_count = 0
        self.errors_count = 0
    
    def generate_track_id(self, file_path: Path) -> str:
        """
        Genera ID único para un track basado en path hash
        """
        # Usar hash simple del path + timestamp
        base = str(file_path).lower()
        # Reemplazar caracteres especiales
        safe_name = "".join(c if c.isalnum() else "_" for c in base)
        # Obtener hash simple
        hash_val = hash(file_path) & 0xFFFFFFFF
        return f"track_{abs(hash_val):08x}"
    
    def extract_metadata(self, audio_path: Path) -> Optional[Dict[str, Any]]:
        """
        Extrae metadatos de archivo de audio usando mutagen
        Muy ligero y eficiente
        """
        ext = audio_path.suffix.lower()
        
        if ext not in SUPPORTED_AUDIO:
            return None
        
        try:
            # Import mutagen solo cuando es necesario (lazy)
            from mutagen import File
            
            audio_file = File(audio_path)
            
            if audio_file is None:
                logger.warning(f"No se pudo leer: {audio_path}")
                return None
            
            # Extraer metadatos según el tipo de archivo
            title = self._get_metadata(audio_file, 'title') or audio_path.stem
            artist = self._get_metadata(audio_file, 'artist') or 'Desconocido'
            album = self._get_metadata(audio_file, 'album') or 'Sin álbum'
            
            # Duración
            duration = 0.0
            if hasattr(audio_file.info, 'length'):
                duration = float(audio_file.info.length)
            
            # Género
            genre = self._get_metadata(audio_file, 'genre') or 'Sin género'
            
            # Año
            year = self._get_metadata(audio_file, 'date') or ''
            
            # Generar ID
            track_id = self.generate_track_id(audio_path)
            
            # Buscar portada
            cover_path = self._find_cover_file(audio_path)
            
            metadata = {
                'id': track_id,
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
            
            return metadata
            
        except Exception as e:
            logger.error(f"Error extrayendo metadata de {audio_path}: {e}")
            self.errors_count += 1
            return None
    
    def _get_metadata(self, audio_file, key: str) -> Any:
        """
        Extrae valor de metadato de mutagen de forma segura
        """
        mapping = {
            'title': ['title', 'TItle', 'TIT2', 'song'],
            'artist': ['artist', 'ARTIST', 'TPE1', 'author'],
            'album': ['album', 'ALBUM', 'TALB', 'album'],
            'genre': ['genre', 'GENRE', 'TCON', 'genre'],
            'date': ['date', 'DATE', 'TDRC', 'year', ' TYER']
        }
        
        keys = mapping.get(key, [key])
        
        for k in keys:
            if hasattr(audio_file, k):
                val = getattr(audio_file, k)
                if isinstance(val, (list, tuple)) and len(val) > 0:
                    return str(val[0]) if isinstance(val[0], (list, tuple)) else val[0]
                elif isinstance(val, str):
                    return val
        
        return None
    
    def _find_cover_file(self, audio_path: Path) -> Optional[Path]:
        """
        Busca archivo de portada en el mismo directorio
        Prioriza nombres: cover.jpg, cover.png, folder.jpg, etc.
        """
        common_names = [
            'cover.jpg', 'cover.jpeg', 'cover.png',
            'folder.jpg', 'folder.jpeg', 'folder.png',
            'albumart.jpg', 'albumart_small.jpg',
            'front.jpg', 'front.png'
        ]
        
        parent = audio_path.parent
        
        # Primero buscar nombres específicos
        for name in common_names:
            cover = parent / name
            if cover.exists():
                return cover
        
        # Buscar cualquier imagen en el directorio
        for ext in COVER_EXTENSIONS:
            for cover in parent.glob(f'*{ext}'):
                return cover
        
        return None
    
    def scan_folder(self, folder_path: str) -> Dict[str, Any]:
        """
        Escanea carpeta de música y actualiza repositorio
        """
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
        
        # Obtener tracks existentes
        existing_tracks = self.repository.storage.get_all_tracks()
        
        # Recorrer archivos de audio
        tracks_added = []
        
        for audio_file in folder.rglob('*'):
            # Saltar archivos no de audio
            if audio_file.suffix.lower() not in SUPPORTED_AUDIO:
                continue
            
            # Saltar archivos ocultos
            if audio_file.name.startswith('.'):
                continue
            
            result['tracks_found'] += 1
            
            # Extraer metadatos
            metadata = self.extract_metadata(audio_file)
            
            if metadata is None:
                result['errors'] += 1
                continue
            
            track_id = metadata['id']
            
            # Verificar si ya existe (actualizar)
            if track_id in existing_tracks:
                # Solo actualizar si el archivo cambió
                existing = existing_tracks[track_id]
                if existing.get('file_size') != metadata.get('file_size'):
                    self.repository.storage.add_track(metadata)
                    result['tracks_updated'] += 1
                    logger.info(f"Track actualizado: {track_id}")
            else:
                # Agregar nuevo track
                self.repository.storage.add_track(metadata)
                result['tracks_added'] += 1
                tracks_added.append(metadata)
        
        # Crear playlist por defecto si hay tracks
        if tracks_added:
            self._create_default_playlist(tracks_added, folder)
        
        result['duration_seconds'] = round(time.time() - start_time, 2)
        result['message'] = f"Escaneo completado. Encontrados: {result['tracks_found']}, Agregados: {result['tracks_added']}, Actualizados: {result['tracks_updated']}"
        
        # Actualizar timestamp de escaneo
        self.repository.storage.update_scan_timestamp()
        
        return result
    
    def _create_default_playlist(self, tracks: List[Dict[str, Any]], folder: Path):
        """
        Crea playlist por defecto con todos los tracks escaneados
        """
        from .repository import generate_uuid
        
        playlist_id = generate_uuid()
        
        playlist = {
            'id': playlist_id,
            'title': folder.name,
            'description': f'Playlist creada automáticamente desde {folder.name}',
            'cover_path': '',
            'tracks': [t['id'] for t in tracks],
            'created_at': datetime.utcnow().isoformat(),
            'scan_folder': str(folder)
        }
        
        self.repository.storage.add_playlist(playlist)
        logger.info(f"Playlist creada: {playlist_id} con {len(tracks)} tracks")


def generate_uuid() -> str:
    """
    Genera UUID simple sin dependencias externas
    """
    import time
    import random
    
    # Simple UUID v4-like
    timestamp = int(time.time() * 1000)
    rand = random.randint(0, 0xFFFFFFFF)
    
    return f"{timestamp:x}-{''.join(format(random.randint(0, 255), '02x') for _ in range(3))}-{rand:x}"