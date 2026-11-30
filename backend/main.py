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
import resource
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, Tuple

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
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
    version="1.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc"
)


# CORS para Spufy
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://spufy.online",
        "https://www.spufy.online",
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5500"
    ],
    allow_credentials=False,
    allow_methods=["GET", "HEAD", "POST", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=[
        "Content-Length",
        "Content-Range",
        "Accept-Ranges"
    ],
)

# Token de escaneo (para POST /api/scan)
# En producción, usar variable de entorno más segura
SCAN_TOKEN = os.environ.get('PUFY_SCAN_TOKEN', 'spufy_scan_token_2024')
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
    '.png': 'image/png'
}


@app.on_event("startup")
async def startup_event():
    """
    Inicialización al arrancar el servidor
    """
    logger.info("Iniciando Spufy Backend...")
    
    # Registrar uso de memoria inicial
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
    
    # Fallback usando resource module
    mem_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {
        'rss_mb': round(mem_kb / 1024, 2),
        'rss_kb': mem_kb
    }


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
        "version": "1.0.0"
    })


@app.get("/api/home", tags=["Home"])
async def get_home():
    """
    Devuelve todas las canciones y playlists de Spufy.
    """
    playlists = repository.get_home_playlists(limit=50)
    tracks = repository.get_all_tracks()

    return JSONResponse({
        "playlists": playlists,
        "tracks": list(tracks.values()) if isinstance(tracks, dict) else tracks,
        "total": len(tracks),
        "timestamp": datetime.utcnow().isoformat() + "Z"
    })


@app.get("/api/playlists/{playlist_id}", tags=["Playlists"])
async def get_playlist(playlist_id: str):
    """
    Devuelve playlist completa con metadatos y lista de canciones
    
    Registra el acceso para actualizar la prioridad predictiva
    """
    playlist = repository.get_playlist_by_id(playlist_id)
    
    if playlist is None:
        raise HTTPException(
            status_code=HTTP_404_NOT_FOUND,
            detail=f"Playlist {playlist_id} no encontrada"
        )
    
    # Registrar acceso
    repository.record_playlist_access(playlist_id)
    
    # Obtener metadatos completos de canciones
    tracks = []
    for track_id in playlist.get('tracks', []):
        track = repository.get_track_by_id(track_id)
        if track:
            tracks.append(track)
    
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
    
    cover_path = Path(track.get('cover_path', ''))
    
    if not cover_path.exists():
        # Portada por defecto (generada o placeholder)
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


@app.post("/api/scan", tags=["Admin"])
async def scan_music(
    folder: str,
    token: Optional[str] = Header(None, alias="X-Scan-Token"),
    authorization: Optional[str] = Header(None, alias="Authorization")
):
    # El resto de tu código original continúa aquí
    """
    Escanea carpeta de música y actualiza almacenamiento
    
    Seguridad:
    - Token en header 'X-Scan-Token' o 'Authorization: Bearer <token>'
    - Carpeta configurable vía header 'PUFY_MUSIC_FOLDER' o parámetro
    
    El escaneo:
    - Usa mutagen para extraer metadatos (muy ligero)
    - Actualiza JSON de forma atómica
    - Crea playlists por carpeta
    """
    # Verificar token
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
    
    # Ejecutar escaneo
    result = repository.scan_music_folder(scan_folder)
    
    return JSONResponse({
        "success": result['success'],
        "tracks_found": result['tracks_found'],
        "tracks_added": result['tracks_added'],
        "tracks_updated": result['tracks_updated'],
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