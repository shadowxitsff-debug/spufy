# -*- coding: utf-8 -*-
"""
Spufy - Plataforma Privada de Streaming Musical
Backend ultra-ligero para Debian Linux (Core 2 Duo, 2GB RAM)

Arquitectura:
- FastAPI + Uvicorn (1 worker)
- Almacenamiento JSON atómico
- Streaming HTTP Range
- Indexación en memoria para búsquedas O(1)
"""

import os
import sys
import json
import logging
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, Tuple

try:  # El módulo resource solo existe en Unix; el backend objetivo es Debian.
    import resource
except ImportError:  # pragma: no cover - compatibilidad Windows
    resource = None

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import (
    JSONResponse,
    StreamingResponse,
    FileResponse,
    RedirectResponse,
)
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from starlette.status import HTTP_206_PARTIAL_CONTENT, HTTP_404_NOT_FOUND
import uvicorn

# Importar repositorio
from data.repository import get_repository, SpufyRepository

# Configuración logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)

# Instancia FastAPI
app = FastAPI(
    title="Spufy API",
    description="Plataforma privada de streaming musical - Backend ultra-ligero",
    version="1.1.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc"
)


# CORS para Spufy
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "Content-Length",
        "Content-Range",
        "Accept-Ranges"
    ],
)

# Token de escaneo opcional (para POST /api/scan).
# Si PUFY_SCAN_TOKEN está vacío o no se define, el escaneo no pide token.
SCAN_TOKEN = os.environ.get('PUFY_SCAN_TOKEN', '').strip()
MUSIC_FOLDER = os.environ.get('PUFY_MUSIC_FOLDER', '/var/music')

# Content-Type mapping
AUDIO_CONTENT_TYPES = {
    '.mp3': 'audio/mpeg',
    '.flac': 'audio/flac',
    '.wav': 'audio/wav'
}

COVER_CONTENT_TYPES = {
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.png': 'image/png',
    '.webp': 'image/webp'
}


@app.on_event("startup")
async def startup_event():
    """
    Inicialización al arrancar el servidor
    """
    logger.info("Iniciando Spufy Backend...")
    
    # Registrar uso de memoria inicial
    if resource is not None:
        mem_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        logger.info(f"Memoria inicial: {mem_kb / 1024:.2f} MB")
    
    # Cargar repositorio (ya hace loading de JSON)
    global repository
    repository = get_repository()
    
    logger.info("Spufy Backend iniciado correctamente")


@app.on_event("shutdown")
async def shutdown_event():
    """
    Limpieza al apagar el servidor
    """
    logger.info("Apagando Spufy Backend...")
    
    if repository:
        repository.shutdown()
    
    logger.info("Spufy Backend apagado")


# ==================== UTILIDADES ====================

def get_memory_usage() -> Dict[str, float]:
    """
    Obtiene uso de memoria del proceso en MB
    Muy ligero, sin dependencias externas
    """
    # Linux: usar /proc/self/status
    try:
        with open('/proc/self/status', 'r') as f:
            for line in f:
                if line.startswith('VmRSS:'):
                    # VmRSS: 12345 kB
                    kb = int(line.split()[1])
                    return {
                        'rss_mb': round(kb / 1024, 2),
                        'rss_kb': kb
                    }
    except Exception:
        pass
    
    # Fallback usando resource module (solo Unix)
    if resource is not None:
        mem_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return {
            'rss_mb': round(mem_kb / 1024, 2),
            'rss_kb': mem_kb
        }

    return {'rss_mb': 0.0, 'rss_kb': 0}


def format_bytes(size: int) -> str:
    """Formatea bytes a unidad legible"""
    for unit in ['B', 'KB', 'MB', 'GB']:
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def calculate_etag(file_path: Path) -> str:
    """Calcula ETag simple basado en contenido + modificación"""
    stat = file_path.stat()
    return f"{stat.st_size}-{stat.st_mtime}"


# Lock para evitar escaneos concurrentes (el escaneo corre en un hilo aparte).
_SCAN_LOCK = threading.Lock()


def serialize_track(track: Dict[str, Any], include_lyrics: bool = False) -> Dict[str, Any]:
    """
    Prepara una pista para la API sin romper el formato existente.

    - No envía la letra en listados masivos (ahorra RAM/ancho de banda).
    - Expone has_lyrics / has_cover para que el cliente decida qué pedir.
    """
    data = dict(track)

    lyrics = str(data.get("lyrics") or "")
    if not include_lyrics:
        data.pop("lyrics", None)
    data["has_lyrics"] = bool(lyrics.strip())

    cover_path = str(data.get("cover_path") or "").strip()
    has_local_cover = bool(cover_path) and Path(cover_path).is_file()
    data["has_cover"] = bool(has_local_cover or str(data.get("cover_url") or "").strip())

    return data


def get_serialized_tracks() -> list:
    """Catálogo actual serializado y ordenado de forma estable."""
    tracks = repository.get_all_tracks() or {}
    result = [serialize_track(track) for track in tracks.values()]
    result.sort(key=lambda item: (
        str(item.get("artist") or "").lower(),
        str(item.get("title") or "").lower(),
    ))
    return result


# ==================== ENDPOINTS ====================

@app.get("/api/health", tags=["Health"])
async def health_check():
    """
    Estado ligero del servidor y uso de memoria
    
    Retorna información esencial sin sobreesfuerzo:
    - Estado del servidor
    - Uso de memoria del proceso
    - Timestamp
    """
    mem = get_memory_usage()
    
    return JSONResponse({
        "status": "healthy",
        "server": "spufy-backend",
        "memory": {
            "rss_mb": mem['rss_mb'],
            "rss_kb": mem['rss_kb']
        },
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "version": "1.1.0"
    })


@app.get("/api/home", tags=["Home"])
async def get_home():
    """
    Devuelve el catálogo de canciones.

    Las playlists son gestionadas por el frontend. Para no romper la API
    existente se expone una vista efímera "library" (solo lectura, no se
    almacena en disco) con el catálogo completo.
    """
    tracks = get_serialized_tracks()

    playlists = []
    if tracks:
        playlists.append({
            "id": "library",
            "title": "Biblioteca",
            "description": f"{len(tracks)} canciones",
            "cover_path": tracks[0].get("cover_path", "") or "",
            "track_count": len(tracks),
            "access_count": 0,
            "first_track": tracks[0],
            "tracks": tracks,
        })

    return JSONResponse({
        "playlists": playlists,
        "tracks": tracks,
        "total": len(tracks),
        "timestamp": datetime.utcnow().isoformat() + "Z"
    })


@app.get("/api/playlists/{playlist_id}", tags=["Playlists"])
async def get_playlist(playlist_id: str):
    """
    Compatibilidad de lectura para clientes que ya usan esta ruta.

    - El id especial "library" devuelve el catálogo actual (vista efímera).
    - No se registran accesos ni se crean/modifican playlists en el servidor.
    - Las playlists reales las gestiona el frontend.
    """
    if playlist_id in ("library", "spufy-library"):
        tracks = get_serialized_tracks()
        return JSONResponse({
            'id': 'library',
            'title': 'Biblioteca',
            'description': f'{len(tracks)} canciones',
            'cover_path': tracks[0].get('cover_path', '') if tracks else '',
            'track_count': len(tracks),
            'tracks': tracks,
            'created_at': None,
            'timestamp': datetime.utcnow().isoformat() + "Z"
        })

    playlist = repository.get_playlist_by_id(playlist_id)

    if playlist is None:
        raise HTTPException(
            status_code=HTTP_404_NOT_FOUND,
            detail=f"Playlist {playlist_id} no encontrada"
        )

    # Obtener metadatos completos de canciones
    tracks = []
    for track_id in playlist.get('tracks', []):
        track = repository.get_track_by_id(track_id)
        if track:
            tracks.append(serialize_track(track))

    result = {
        'id': playlist.get('id'),
        'title': playlist.get('title'),
        'description': playlist.get('description', ''),
        'cover_path': playlist.get('cover_path', ''),
        'track_count': len(tracks),
        'tracks': tracks,
        'created_at': playlist.get('created_at'),
        'timestamp': datetime.utcnow().isoformat() + "Z"
    }

    return JSONResponse(result)


def read_in_chunks(file_object, chunk_size: int = 8192):
    """
    Generador para leer archivos en chunks
    Muy eficiente en memoria
    """
    while True:
        data = file_object.read(chunk_size)
        if not data:
            break
        yield data


@app.get("/api/stream/{track_id}", tags=["Streaming"])
async def stream_audio(
    track_id: str,
    request: Request,
    range_header: Optional[str] = Header(None)
):
    """
    Streaming de audio con soporte HTTP Range
    
    Soporta:
    - Archivos .mp3, .flac, .wav
    - HTTP Range (206 Partial Content)
    - Precarga predictiva del navegador
    
    El cliente puede pedir fragmentos específicos:
    - bytes=0-65535 para precargar inicio
    - bytes=65536- para continuar
    """
    track = repository.get_track_by_id(track_id)
    
    if track is None:
        raise HTTPException(
            status_code=HTTP_404_NOT_FOUND,
            detail=f"Track {track_id} no encontrado"
        )
    
    audio_path = Path(track.get('file_path', ''))
    ext = audio_path.suffix.lower()
    
    if not audio_path.exists():
        raise HTTPException(
            status_code=HTTP_404_NOT_FOUND,
            detail=f"Archivo de audio no encontrado"
        )
    
    # Determinar Content-Type
    content_type = AUDIO_CONTENT_TYPES.get(ext, 'application/octet-stream')
    
    # Tamaño total del archivo
    file_size = audio_path.stat().st_size
    
    # Manejar header Range
    range_header = request.headers.get('range')
    
    if range_header:
        # Parsear header Range: "bytes=0-65535" o "bytes=0-"
        try:
            # Extraer valores
            range_part = range_header.replace('bytes=', '')
            start_str, end_str = range_part.split('-')
            
            start = int(start_str) if start_str else 0
            end = int(end_str) if end_str else file_size - 1
            
            # Validar límites
            start = max(0, min(start, file_size - 1))
            end = max(start, min(end, file_size - 1))
            
            # Calcular tamaño del segmento
            content_length = end - start + 1
            
        except (ValueError, IndexError):
            start = 0
            end = file_size - 1
            content_length = file_size
    else:
        # Sin Range header, enviar todo el archivo
        start = 0
        end = file_size - 1
        content_length = file_size
    
    # Crear ETag
    etag = calculate_etag(audio_path)
    
    # Verificar si el cliente tiene el recurso (304 Not Modified)
    if_match = request.headers.get('if-match')
    if if_match and if_match.replace('"', '') == etag and start == 0:
        return Response(status_code=304)
    
    # Generador async para streaming
    async def file_generator():
        with open(audio_path, 'rb') as f:
            f.seek(start)
            remaining = content_length
            
            while remaining > 0:
                chunk_size = min(8192, remaining)
                data = f.read(chunk_size)
                if not data:
                    break
                yield data
                remaining -= len(data)
    
    # Construir headers
    headers = {
        'Accept-Ranges': 'bytes',
        'Content-Type': content_type,
        'Content-Length': str(content_length),
        'Content-Range': f'bytes {start}-{end}/{file_size}',
        'ETag': f'"{etag}"',
        'Cache-Control': 'no-cache',
        'Connection': 'close'
    }
    
    # Retornar 206 Partial Content si hay Range
    status_code = HTTP_206_PARTIAL_CONTENT if range_header else 200
    
    return StreamingResponse(
        file_generator(),
        status_code=status_code,
        headers=headers
    )


@app.get("/api/cover/{track_id}", tags=["Covers"])
async def get_cover(
    track_id: str,
    request: Request
):
    """
    Entrega imagen de portada con cabeceras de caché HTTP
    
    Headers de caché:
    - ETag para validación
    - Cache-Control para navegador
    - Last-Modified
    
    El navegador puede usar Cache API o IndexedDB para guardar
    """
    track = repository.get_track_by_id(track_id)
    
    if track is None:
        raise HTTPException(
            status_code=HTTP_404_NOT_FOUND,
            detail=f"Track {track_id} no encontrado"
        )
    
    cover_value = str(track.get('cover_path') or '').strip()
    cover_path = Path(cover_value) if cover_value else None

    if cover_path is None or not cover_path.is_file():
        # Si la descarga local falló pero tenemos URL oficial, redirigimos.
        cover_url = str(track.get('cover_url') or '').strip()
        if cover_url:
            return RedirectResponse(
                url=cover_url,
                status_code=302,
                headers={'Cache-Control': 'public, max-age=604800'}
            )

        raise HTTPException(
            status_code=HTTP_404_NOT_FOUND,
            detail=f"Portada no disponible para track {track_id}"
        )
    
    ext = cover_path.suffix.lower()
    content_type = COVER_CONTENT_TYPES.get(ext, 'application/octet-stream')
    
    file_size = cover_path.stat().st_size
    etag = calculate_etag(cover_path)
    
    # Verificar ETags
    if_none_match = request.headers.get('if-none-match')
    if if_none_match == f'"{etag}"':
        return Response(status_code=304)
    
    # Generar respuesta
    return FileResponse(
        cover_path,
        media_type=content_type,
        headers={
            'ETag': f'"{etag}"',
            'Content-Length': str(file_size),
            'Cache-Control': 'public, max-age=31536000',  # 1 año
            'Last-Modified': datetime.utcfromtimestamp(
                cover_path.stat().st_mtime
            ).strftime('%a, %d %b %Y %H:%M:%S GMT'),
            'Accept-Ranges': 'bytes'
        }
    )


@app.get("/api/lyrics/{track_id}", tags=["Lyrics"])
async def get_lyrics(track_id: str):
    """
    Devuelve la letra asociada a una canción.

    La letra se obtuvo automáticamente durante el escaneo. Si no existe,
    se devuelve el campo vacío (nunca contenido inventado).
    """
    track = repository.get_track_by_id(track_id)

    if track is None:
        raise HTTPException(
            status_code=HTTP_404_NOT_FOUND,
            detail=f"Track {track_id} no encontrado"
        )

    lyrics = str(track.get('lyrics') or '')
    return JSONResponse({
        "track_id": track_id,
        "available": bool(lyrics.strip()),
        "lyrics": lyrics,
        "source": track.get('lyrics_source', '') or '',
        "timestamp": datetime.utcnow().isoformat() + "Z"
    })


def _perform_scan(folder_path: str) -> Dict[str, Any]:
    """Ejecuta el escaneo en un hilo, serializando escaneos concurrentes."""
    if not _SCAN_LOCK.acquire(blocking=False):
        return {"busy": True}
    try:
        return repository.scan_music_folder(folder_path)
    finally:
        _SCAN_LOCK.release()


@app.post("/api/scan", tags=["Admin"])
async def scan_music(
    folder: str,
    token: Optional[str] = Header(None, alias="X-Scan-Token"),
    authorization: Optional[str] = Header(None, alias="Authorization")
):
    """
    Escanea una carpeta de música y actualiza el catálogo.

    El token es opcional: solo se exige si PUFY_SCAN_TOKEN está definido
    en el servidor. Si no se configura, el escaneo queda abierto.

    Durante el escaneo, cada canción se reconoce automáticamente:
    metadatos (mutagen), MusicBrainz y, si es necesario, AcoustID.
    También se buscan portada y letra. Las playlists NO se crean ni se
    almacenan en el backend.
    """
    # Solo verificamos token si el administrador configuró uno.
    if SCAN_TOKEN:
        token_valid = False

        # Header X-Scan-Token
        if token and token == SCAN_TOKEN:
            token_valid = True

        # Header Authorization: Bearer <token>
        if not token_valid and authorization:
            if authorization.startswith('Bearer '):
                auth_token = authorization[7:]
                if auth_token == SCAN_TOKEN:
                    token_valid = True

        if not token_valid:
            raise HTTPException(
                status_code=401,
                detail="Token de escaneo inválido. Use X-Scan-Token o Authorization header"
            )

    # Determinar carpeta
    scan_folder = folder or MUSIC_FOLDER

    logger.info(f"Iniciando escaneo de: {scan_folder}")

    # El escaneo es síncrono y usa red: se ejecuta en un hilo para no
    # bloquear el event loop (streaming/health siguen respondiendo).
    try:
        result = await run_in_threadpool(_perform_scan, scan_folder)
    except RuntimeError as exc:
        # Ocurre si el sistema limita los hilos/procesos del usuario
        # (por ejemplo, LimitNPROC demasiado bajo en systemd). En ese caso
        # ejecutamos el escaneo en el event loop para no devolver un 500.
        if "can't start new thread" not in str(exc).lower():
            raise
        logger.warning(
            "No se pudo crear un hilo para el escaneo (%s). "
            "Ejecutando en el event loop; revisa LimitNPROC/TasksMax.",
            exc,
        )
        result = _perform_scan(scan_folder)

    if result.get("busy"):
        raise HTTPException(
            status_code=409,
            detail="Ya hay un escaneo en curso. Inténtalo de nuevo al terminar."
        )

    return JSONResponse({
        "success": result['success'],
        "tracks_found": result['tracks_found'],
        "tracks_added": result['tracks_added'],
        "tracks_updated": result['tracks_updated'],
        "tracks_enriched": result.get('tracks_enriched', 0),
        "tracks_duplicated": result.get('tracks_duplicated', 0),
        "errors": result['errors'],
        "duration_seconds": result['duration_seconds'],
        "message": result['message'],
        "scan_timestamp": datetime.utcnow().isoformat() + "Z"
    })


# ==================== ERROR HANDLERS ====================

@app.exception_handler(404)
async def not_found_handler(request, exc):
    return JSONResponse(
        {"error": "Not Found", "detail": str(exc)},
        status_code=404
    )


@app.exception_handler(500)
async def internal_error_handler(request, exc):
    return JSONResponse(
        {"error": "Internal Server Error", "detail": str(exc)},
        status_code=500
    )


# ==================== MAIN ====================

if __name__ == "__main__":
    # Configuración del servidor
    HOST = os.environ.get('PUFY_HOST', '0.0.0.0')
    PORT = int(os.environ.get('PUFY_PORT', 8000))
    
    # Uvicorn con 1 worker (mínimo uso de RAM)
    # Nos threads limitados para Core 2 Duo
    workers = int(os.environ.get('PUFY_WORKERS', 1))
    
    logger.info(f"Arrancando Spufy Backend en {HOST}:{PORT}")
    logger.info(f"Workers: {workers}, Carpeta música: {MUSIC_FOLDER}")
    
    uvicorn.run(
        app,
        host=HOST,
        port=PORT,
        workers=workers,
        log_level="info",
        access_log=True,
        # Opciones de rendimiento
        timeout_keep_alive=30,
        limit_concurrency=100,
        limit_max_requests=1000,  # Reiniciar proceso para liberar memoria
    )