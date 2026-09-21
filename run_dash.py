import sys
from pathlib import Path
root_dir = str(Path(__file__).resolve().parent)
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from dotenv import load_dotenv

load_dotenv(Path(root_dir) / ".env")

from src.dash_app.app import app

if __name__ == "__main__":
    app.run(debug=False, port=8050, threaded=True)
