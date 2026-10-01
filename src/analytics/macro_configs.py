import json
import os
from typing import Dict, Any

class MacroConfigs:
    def __init__(self, config_dir: str = "config"):
        self.config_dir = config_dir
        os.makedirs(self.config_dir, exist_ok=True)
        self.config_file = os.path.join(self.config_dir, "macro_views.json")
        self._configs = self._load()

    def _load(self) -> Dict[str, Any]:
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, "r") as f:
                    return json.load(f)
            except Exception:
                return {}
        return {}

    def save_view(self, name: str, view_data: Dict[str, Any]):
        """Save a macro view configuration."""
        self._configs[name] = view_data
        with open(self.config_file, "w") as f:
            json.dump(self._configs, f, indent=4)

    def load_view(self, name: str) -> Dict[str, Any]:
        """Load a macro view configuration."""
        return self._configs.get(name, {})
        
    def get_all_views(self) -> Dict[str, Any]:
        return self._configs
