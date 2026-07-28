import dash
from dash import html, dcc, Input, Output, State, callback
import dash_bootstrap_components as dbc
import base64
import tempfile
import os
from src.dashboard.engines.pdf_to_markdown_engine import MarkItDownEngine

def layout():
    return dbc.Container([
        html.H2("📄 Document to Markdown Parser", className="mb-4 text-primary"),
        html.P("Extract text, tables, and images from PDF, Office docs, HTML, and more into structured markdown for LLM ingestion.", className="lead text-muted"),
        
        dcc.Upload(
            id='doc-upload',
            children=html.Div([
                'Drag and Drop or ',
                html.A('Select a Document')
            ]),
            style={
                'width': '100%',
                'height': '120px',
                'lineHeight': '120px',
                'borderWidth': '2px',
                'borderStyle': 'dashed',
                'borderRadius': '10px',
                'textAlign': 'center',
                'margin': '20px 0'
            },
            multiple=False
        ),
        
        dcc.Loading(html.Div(id="doc-output", className="mt-4"))
    ], fluid=True, className="mt-4")


@callback(
    Output("doc-output", "children"),
    Input("doc-upload", "contents"),
    State("doc-upload", "filename"),
    prevent_initial_call=True
)
def parse_document(contents, filename):
    if contents is None:
        return html.Div()
        
    try:
        content_type, content_string = contents.split(',')
        decoded = base64.b64decode(content_string)
        if len(decoded) > 20 * 1024 * 1024:
            return dbc.Alert(f"File '{filename}' exceeds maximum allowed size of 20MB ({len(decoded)/(1024*1024):.1f}MB).", color="warning")
        
        # Determine the file extension to pass it correctly to tempfile
        ext = os.path.splitext(filename)[1].lower()
        if not ext:
            ext = ".tmp"
            
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
            tmp.write(decoded)
            tmp_path = tmp.name
            
        try:
            engine = MarkItDownEngine()
            result = engine.convert_path(tmp_path)
            
            if result.get("success"):
                md_text = result.get("text", "")
                return dbc.Alert([
                    html.H4(f"Successfully processed {filename}", className="alert-heading"),
                    html.Hr(),
                    dcc.Markdown(md_text, style={"maxHeight": "400px", "overflowY": "auto", "backgroundColor": "#1e1e1e", "padding": "10px", "borderRadius": "5px"})
                ], color="success")
            else:
                error_msg = result.get("error", "Unknown error")
                return dbc.Alert(f"Error parsing document: {error_msg}", color="danger")
                
        except Exception as e:
            return dbc.Alert(f"Error during document conversion: {e}", color="danger")
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
                
    except Exception as e:
        return dbc.Alert(f"Error parsing document: {e}", color="danger")

