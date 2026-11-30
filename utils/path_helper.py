import sys
import os

def resource_path(relative_path: str) -> str:
    """Absolute path to a resource, for development and PyInstaller bundles."""
    try:
        base_path = sys._MEIPASS  # PyInstaller temp folder
    except AttributeError:
        # Use the project root, not the utils folder
        base_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_path, relative_path)
