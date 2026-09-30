import streamlit.web.cli as stcli
import os
import sys

def resolve_path(path):
    basedir = os.path.dirname(__file__)
    return os.path.join(basedir, path)

if __name__ == "__main__":
    # Force the port to 8050, bind to localhost, and ensure no other configs override
    os.environ["STREAMLIT_SERVER_PORT"] = "8050"
    os.environ["STREAMLIT_SERVER_ADDRESS"] = "127.0.0.1"
    
    sys.argv = [
        "streamlit",
        "run",
        resolve_path("pikachu.py"),
        "--server.port", "8050",
        "--server.address", "127.0.0.1"
    ]
    sys.exit(stcli.main())
