import sys, os, warnings
try:
    from langchain_core._api.deprecation import LangChainPendingDeprecationWarning
    warnings.filterwarnings("ignore", category=LangChainPendingDeprecationWarning)
except ImportError:
    pass
warnings.filterwarnings("ignore", message=r".*allowed_objects.*")
os.environ['STREAMLIT_LOG_LEVEL'] = 'error'

from pathlib import Path
root_dir = str(Path(__file__).resolve().parent)
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from dotenv import load_dotenv

load_dotenv(Path(root_dir) / ".env", override=True)

import pikachu_dash

if __name__ == "__main__":
    port = int(os.environ.get('PORT', 8050))
    print(f'Serving Dash app on http://0.0.0.0:{port}...', flush=True)
    try:
        from waitress import serve
        serve(pikachu_dash.app.server, host="0.0.0.0", port=port, threads=8)
    except ImportError:
        from werkzeug.serving import make_server
        http_server = make_server("0.0.0.0", port, pikachu_dash.app.server, threaded=True)
        http_server.serve_forever()

