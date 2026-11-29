# -*- coding: utf-8 -*-
"""
Módulo de datos para Spufy - Plataforma de streaming musical
Contiene el motor de almacenamiento basado en JSON con respaldo atómico
"""

from .repository import SpufyRepository, get_repository, JSONStorage
from .scanner import MusicScanner, generate_uuid

__all__ = [
    'SpufyRepository',
    'get_repository',
    'JSONStorage',
    'MusicScanner',
    'generate_uuid'
]