"""Caminhos do jogo e leitura/gravação das configurações salvas."""

import json
import os


def script_dir():
    """Pasta do jogo: a que contém __main__.py e a pasta imagens (uma acima de lorota/)."""
    try:
        return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    except NameError:
        return os.getcwd()


def config_path():
    return os.path.join(script_dir(), "lorota_config.json")


def load_config():
    try:
        with open(config_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(data):
    try:
        with open(config_path(), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError:
        pass
