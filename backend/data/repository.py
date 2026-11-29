# -*- coding: utf-8 -*-
"""
Módulo Repository/Adapter para Spufy Database Engine
Implementa almacenamiento en JSON con escrituras atómicas y backups rotativos
"""

import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any
import threading
import logging

logger = logging.getLogger(__name__)

# Ruta base de datos
DATA_DIR = Path(__file__).parent
BACKUP_DIR = DATA_DIR.parent / "backups"

# Archivos JSON
TRKKS_FILE = DATA_DIR / "tracks.json"
PLAYLISTS_FILE = DATA_DIR / "playlists.json"
STATS_FILE = DATA_DIR / "stats.json"

# Número máximo de backups rotativos
MAX_BACKUPS = 3


class JSONStorage:
    """
    Almacenamiento persistente basado en JSON con:
    - Escrituras atómicas usando os.replace
    - Backups rotativos automáticos (máx 3)
    - Índices en memoria para búsquedas O(1)
    - Thread-safe para uso concurrente
    """
    
    def __init__(self, data_dir: Path = None, backup_dir: Path = None):
        self.data_dir = data_dir or DATA_DIR
        self.backup_dir = backup_dir or BACKUP_DIR
        self._lock = threading.RLock()
        
        # Índices en memoria (diccionarios ligeros)
        self._tracks_index: Dict[str, Dict[str, Any]] = {}
        self._playlists_index: Dict[str, Dict[str, Any]] = {}
        self._stats: Dict[str, Any] = {}
        
        # Asegurar existencia de directorios
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        
        # Cargar datos existentes
        self._load_all()
    
    def _load_all(self):
        """Carga todos los JSON al iniciar"""
        self._load_tracks()
        self._load_playlists()
        self._load_stats()
    
    def _load_tracks(self):
        """Carga tracks.json en el índice en memoria"""
        if TRKKS_FILE.exists():
            try:
                with open(TRKKS_FILE, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self._tracks_index = {k: v for k, v in data.items()}
                logger.info(f"Cargados {len(self._tracks_index)} tracks")
            except json.JSONDecodeError as e:
                logger.error(f"Error al parsear tracks.json: {e}")
                self._tracks_index = {}
    
    def _load_playlists(self):
        """Carga playlists.json en el índice en memoria"""
        if PLAYLISTS_FILE.exists():
            try:
                with open(PLAYLISTS_FILE, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self._playlists_index = {k: v for k, v in data.items()}
                logger.info(f"Cargadas {len(self._playlists_index)} playlists")
            except json.JSONDecodeError as e:
                logger.error(f"Error al parsear playlists.json: {e}")
                self._playlists_index = {}
    
    def _load_stats(self):
        """Carga stats.json en memoria"""
        if STATS_FILE.exists():
            try:
                with open(STATS_FILE, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self._stats = data
                logger.info("Stats cargados")
            except json.JSONDecodeError as e:
                logger.error(f"Error al parsear stats.json: {e}")
                self._stats = {"playlist_access": {}, "scan_timestamp": None}
        else:
            self._stats = {"playlist_access": {}, "scan_timestamp": None}
    
    def _atomic_write(self, filepath: Path, data: Any) -> bool:
        """
        Escritura atómica usando archivo temporal y os.replace
        Garantiza integridad incluso con corte de energía
        """
        temp_path = filepath.with_suffix('.tmp')
        backup_path = filepath.with_suffix('.bak')
        
        try:
            # Escribir en archivo temporal
            with open(temp_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            
            # Crear backup si el archivo existe
            if filepath.exists():
                # Rotar backups: eliminar el más antiguo si hay 3
                self._rotate_backup(filepath)
                shutil.copy2(filepath, backup_path)
            
            # Reemplazar atomicamente
            os.replace(temp_path, filepath)
            return True
            
        except Exception as e:
            logger.error(f"Error en escritura atómica {filepath}: {e}")
            # Limpiar archivo temporal si existe
            if temp_path.exists():
                temp_path.unlink()
            return False
    
    def _rotate_backup(self, filepath: Path):
        """Rotación de backups: mantiene máximo MAX_BACKUPS archivos"""
        # Buscar backups existentes
        backup_suffixes = []
        
        # Backup principal .bak se convierte en .bak.1
        bak_path = filepath.with_suffix('.bak')
        if bak_path.exists():
            bak_path.rename(filepath.with_suffix('.bak.1'))
        
        # Renombrar backups numerados .1 -> .2, .2 -> .3, etc.
        for i in range(MAX_BACKUPS - 1, 0, -1):
            old_backup = filepath.with_suffix(f'.bak.{i}')
            new_backup = filepath.with_suffix(f'.bak.{i + 1}')
            if old_backup.exists():
                if i + 1 > MAX_BACKUPS:
                    old_backup.unlink()  # Eliminar el más antiguo
                else:
                    old_backup.rename(new_backup)
    
    # ==================== METODOS PARA TRACKS ====================
    
    def get_track(self, track_id: str) -> Optional[Dict[str, Any]]:
        """Obtiene metadatos de un track por ID"""
        with self._lock:
            return self._tracks_index.get(track_id)
    
    def get_all_tracks(self) -> Dict[str, Dict[str, Any]]:
        """Devuelve todos los tracks indexados"""
        with self._lock:
            return dict(self._tracks_index)
    
    def add_track(self, track: Dict[str, Any]) -> bool:
        """Agrega un nuevo track al índice y persiste"""
        track_id = track.get('id')
        if not track_id:
            return False
        
        with self._lock:
            self._tracks_index[track_id] = track
            return self._atomic_write(TRKKS_FILE, dict(self._tracks_index))
    
    def search_tracks(self, query: str) -> List[Dict[str, Any]]:
        """
        Búsqueda simple por título o artista
        Retorna lista de tracks que coinciden
        """
        query_lower = query.lower()
        results = []
        
        with self._lock:
            for track in self._tracks_index.values():
                title = track.get('title', '').lower()
                artist = track.get('artist', '').lower()
                album = track.get('album', '').lower()
                
                if query_lower in title or query_lower in artist or query_lower in album:
                    results.append(track)
        
        return results
    
    # ==================== METODOS PARA PLAYLISTS ====================
    
    def get_playlist(self, playlist_id: str) -> Optional[Dict[str, Any]]:
        """Obtiene metadatos de una playlist"""
        with self._lock:
            return self._playlists_index.get(playlist_id)
    
    def get_all_playlists(self) -> Dict[str, Dict[str, Any]]:
        """Devuelve todas las playlists ordenadas por frecuencia de acceso"""
        with self._lock:
            # Obtener ordenamiento por frecuencia
            access_count = self._stats.get('playlist_access', {})
            
            # Crear lista ordenada
            sorted_playlists = sorted(
                self._playlists_index.items(),
                key=lambda x: access_count.get(x[0], 0),
                reverse=True
            )
            
            return dict(sorted_playlists)
    
    def add_playlist(self, playlist: Dict[str, Any]) -> bool:
        """Agrega una nueva playlist"""
        playlist_id = playlist.get('id')
        if not playlist_id:
            return False
        
        with self._lock:
            self._playlists_index[playlist_id] = playlist
            return self._atomic_write(PLAYLISTS_FILE, dict(self._playlists_index))
    
    def update_playlist(self, playlist_id: str, playlist: Dict[str, Any]) -> bool:
        """Actualiza una playlist existente"""
        with self._lock:
            if playlist_id not in self._playlists_index:
                return False
            
            self._playlists_index[playlist_id] = playlist
            return self._atomic_write(PLAYLISTS_FILE, dict(self._playlists_index))
    
    def record_playlist_access(self, playlist_id: str) -> bool:
        """Registra acceso a playlist para priorización"""
        with self._lock:
            if 'playlist_access' not in self._stats:
                self._stats['playlist_access'] = {}
            if playlist_id not in self._stats['playlist_access']:
                self._stats['playlist_access'][playlist_id] = 0
            self._stats['playlist_access'][playlist_id] += 1
            return self._atomic_write(STATS_FILE, self._stats)
    
    # ==================== METODOS PARA STATS ====================
    
    def get_stats(self) -> Dict[str, Any]:
        """Obtiene estadísticas del sistema"""
        with self._lock:
            return dict(self._stats)
    
    def update_scan_timestamp(self, timestamp: str = None) -> bool:
        """Actualiza timestamp de último escaneo"""
        with self._lock:
            self._stats['scan_timestamp'] = timestamp or datetime.utcnow().isoformat()
            return self._atomic_write(STATS_FILE, self._stats)
    
    # ==================== MÉTODOS DE RESTABLECIMIENTO ====================
    
    def _playlist_access(self, playlist_id: str) -> int:
        """Helper: obtener contador de acceso"""
        return self._stats.get('playlist_access', {}).get(playlist_id, 0)


class SpufyRepository:
    """
    Interfaz de repositorio principal para Spufy
    Encapsula JSONStorage y provee métodos de alto nivel
    """
    
    def __init__(self, data_dir: Path = None, backup_dir: Path = None):
        self.storage = JSONStorage(data_dir, backup_dir)
    
    def get_track_by_id(self, track_id: str) -> Optional[Dict[str, Any]]:
        """Obtiene track por ID con manejo de errores"""
        return self.storage.get_track(track_id)
    
    def get_playlist_by_id(self, playlist_id: str) -> Optional[Dict[str, Any]]:
        """Obtiene playlist por ID"""
        return self.storage.get_playlist(playlist_id)
    
    def get_home_playlists(self, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Devuelve playlists ordenadas por frecuencia de uso
        Con metadatos de primera canción de cada playlist
        """
        playlists = []
        all_playlists = self.storage.get_all_playlists()
        
        access_count = self.storage._stats.get('playlist_access', {})
        
        for playlist_id, playlist_data in all_playlists.items():
            tracks = playlist_data.get('tracks', [])
            first_track_id = tracks[0] if tracks else None
            
            first_track = None
            if first_track_id:
                first_track = self.storage.get_track(first_track_id)
            
            playlists.append({
                'id': playlist_id,
                'title': playlist_data.get('title'),
                'description': playlist_data.get('description', ''),
                'cover_path': playlist_data.get('cover_path', ''),
                'track_count': len(tracks),
                'access_count': access_count.get(playlist_id, 0),
                'first_track': first_track
            })
        
        # Por frecuencia (ya ordenado)
        return playlists[:limit]
    
    def stream_audio_segment(
        self, 
        track_id: str, 
        start_byte: int, 
        end_byte: int
    ) -> tuple:
        """
        Prepara segmento de audio para streaming
        Retorna (bytes_data, content_type, total_size)
        """
        track = self.storage.get_track(track_id)
        if not track:
            return None, None, 0
        
        audio_path = Path(track.get('file_path', ''))
        if not audio_path.exists():
            return None, None, 0
        
        # Determinar content-type por extensión
        ext = audio_path.suffix.lower()
        content_types = {
            '.mp3': 'audio/mpeg',
            '.flac': 'audio/flac',
            '.wav': 'audio/wav'
        }
        content_type = content_types.get(ext, 'application/octet-stream')
        
        total_size = audio_path.stat().st_size
        
        # Leer segmento (sin cargar todo en memoria)
        with open(audio_path, 'rb') as f:
            f.seek(start_byte)
            segment_size = end_byte - start_byte + 1
            data = f.read(segment_size)
        
        return data, content_type, total_size
    
    def get_cover_image(self, track_id: str) -> tuple:
        """
        Obtiene portada de track
        Retorna (image_bytes, content_type) o (None, None) si no existe
        """
        track = self.storage.get_track(track_id)
        if not track:
            return None, None
        
        cover_path = Path(track.get('cover_path', ''))
        if not cover_path.exists():
            return None, None
        
        with open(cover_path, 'rb') as f:
            data = f.read()
        
        # Determinar content-type
        ext = cover_path.suffix.lower()
        content_types = {
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.png': 'image/png'
        }
        content_type = content_types.get(ext, 'application/octet-stream')
        
        return data, content_type
    
    def scan_music_folder(self, folder_path: str) -> Dict[str, Any]:
        """
        Escanea carpeta de música y actualiza almacenamiento
        Usa mutagen para extraer metadatos
        """
        from .scanner import MusicScanner
        
        scanner = MusicScanner(self.storage)
        result = scanner.scan_folder(folder_path)
        
        return result
    
    def shutdown(self):
        """Limpieza al apagar"""
        # Persistir datos finales
        self.storage._atomic_write(TRKKS_FILE, dict(self.storage._tracks_index))
        self.storage._atomic_write(PLAYLISTS_FILE, dict(self.storage._playlists_index))
        self.storage._atomic_write(STATS_FILE, self.storage._stats)


# Instancia global singleton del repositorio
_repository_instance: SpufyRepository = None
_repository_lock = threading.Lock()


def get_repository() -> SpufyRepository:
    """Obtiene instancia singleton del repositorio"""
    global _repository_instance
    
    with _repository_lock:
        if _repository_instance is None:
            _repository_instance = SpufyRepository()
        return _repository_instance