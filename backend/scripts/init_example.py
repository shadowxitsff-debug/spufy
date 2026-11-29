#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Script de inicialización de ejemplo para Spufy
Crea datos de prueba para verificar que el backend funciona correctamente
"""

import json
import os
from pathlib import Path
from datetime import datetime

# Directorio base
BASE_DIR = Path(__file__).parent.parent
DATA_DIR = BASE_DIR / "data"

# Generar ID simple
def gen_id(prefix):
    import time
    return f"{prefix}_{int(time.time()) % 10000:04d}"

def create_example_data():
    """Crea datos de ejemplo para testing"""
    
    # Crear algunos tracks de ejemplo
    tracks = {}
    artists = ["Queen", "Led Zeppelin", "The Beatles", "Pink Floyd", "Daft Punk"]
    albums = ["A Night at the Opera", "Led Zeppelin IV", "Abbey Road", "Dark Side of the Moon", "Homework"]
    
    for i in range(10):
        track_id = f"track_{i+1:03d}"
        tracks[track_id] = {
            "id": track_id,
            "title": f"Song {i+1}",
            "artist": artists[i % len(artists)],
            "album": albums[i % len(albums)],
            "duration": 180 + i * 10,  # 3-4 minutos
            "genre": "Rock",
            "year": "1970" if i < 5 else "2000",
            "file_path": f"/var/music/{albums[i % len(albums)]}/track_{i+1}.mp3",
            "cover_path": f"/var/music/{albums[i % len(albums)]}/cover.jpg",
            "file_size": 5000000 + i * 100000,  # ~5-6MB mock
            "file_ext": ".mp3",
            "scan_timestamp": datetime.utcnow().isoformat()
        }
    
    # Crear playlists
    playlists = {}
    
    # Playlist 1: Rock Classics
    playlist_id_1 = "pl_rock_001"
    playlists[playlist_id_1] = {
        "id": playlist_id_1,
        "title": "Rock Classics",
        "description": "Las mejores canciones de rock clásico",
        "cover_path": "/var/music/covers/rock_classics.jpg",
        "tracks": ["track_001", "track_002", "track_003", "track_004", "track_005"],
        "created_at": "2024-01-01T00:00:00.000000Z",
        "scan_folder": "/var/music/rock"
    }
    
    # Playlist 2: Electronic
    playlist_id_2 = "pl_electronic_001"
    playlists[playlist_id_2] = {
        "id": playlist_id_2,
        "title": "Electronic Vibes",
        "description": "Música electrónica y dance",
        "cover_path": "/var/music/covers/electronic.jpg",
        "tracks": ["track_006", "track_007", "track_008", "track_009", "track_010"],
        "created_at": "2024-01-02T00:00:00.000000Z",
        "scan_folder": "/var/music/electronic"
    }
    
    # Stats iniciales
    stats = {
        "playlist_access": {
            "pl_rock_001": 42,
            "pl_electronic_001": 15
        },
        "scan_timestamp": datetime.utcnow().isoformat() + "Z"
    }
    
    # Escribir archivos JSON
    print("Creando datos de ejemplo...")
    
    with open(DATA_DIR / "tracks.json", 'w', encoding='utf-8') as f:
        json.dump(tracks, f, indent=2, ensure_ascii=False)
    print(f"  ✓ tracks.json: {len(tracks)} tracks")
    
    with open(DATA_DIR / "playlists.json", 'w', encoding='utf-8') as f:
        json.dump(playlists, f, indent=2, ensure_ascii=False)
    print(f"  ✓ playlists.json: {len(playlists)} playlists")
    
    with open(DATA_DIR / "stats.json", 'w', encoding='utf-8') as f:
        json.dump(stats, f, indent=2, ensure_ascii=False)
    print(f"  ✓ stats.json")
    
    print("\n✅ Datos de ejemplo creados exitosamente!")
    print("\nPrueba los endpoints:")
    print(f"  curl http://localhost:8000/api/health")
    print(f"  curl http://localhost:8000/api/home")
    print(f"  curl http://localhost:8000/api/playlists/{playlist_id_1}")

if __name__ == "__main__":
    create_example_data()