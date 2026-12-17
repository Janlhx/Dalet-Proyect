"""Imports y constantes compartidas por los módulos de services/nlp (Spec-020)."""

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

try:
    from typesafe_sdk import AsyncTypeSafeClient, Choice, Noul, Score
except ImportError:
    AsyncTypeSafeClient = None
    Choice = None
    Noul = None
    Score = None

import asyncio
import hashlib
import ipaddress
import json
import logging
import os
import re
import time
from urllib.parse import urlparse

import httpx
from dotenv import load_dotenv

from database.repositories.user_repository import UserRepository
from database.sqlite_manager import SQLiteManager
from handlers.modules.dalet_osuanalyzer import OsuAnalyzer
from ui.atoms import DaletAtoms

# services/nlp/_imports.py -> raíz del proyecto
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TELEMETRY_BACKUP_PATH = os.path.join(BASE_DIR, "data", "ai_telemetry.json")

logger = logging.getLogger("dalet.services.nlp")
