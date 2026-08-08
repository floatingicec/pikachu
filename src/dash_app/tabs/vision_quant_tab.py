import dash
from dash import html, dcc, Input, Output, State, callback
import dash_bootstrap_components as dbc
import base64
import os

try:
    from openai import OpenAI
except ImportError:
    OpenAI = None

def layout():
    return dbc.Container([
        html.H2("👁️ Vision Quant Analyst", className="mb-4 text-primary"),
        html.P("Upload charts or data screenshots. The Vision LLM will attempt to extract data points, explain the chart, or generate code to replicate it.", className="lead text-muted"),
        
        dbc.Row([
            dbc.Col([
                dcc.Upload(
                    id='vision-upload',
                    children=html.Div([
                        'Drag and Drop or ',
                        html.A('Select an Image')
                    ]),
                    style={
                        'width': '100%',
                        'height': '120px',
                        'lineHeight': '120px',
                        'borderWidth': '2px',
                        'borderStyle': 'dashed',
                        'borderRadius': '10px',
                        'textAlign': 'center',
                        'margin': '0 0 20px 0'
                    },
                    multiple=False
                ),
                dbc.Textarea(id="vision-prompt", placeholder="Ask a question about the image...", rows=3, className="mb-3"),
                dbc.Button("Analyze Image", id="vision-submit-btn", color="primary", className="w-100")
            ], width=6),
            
            dbc.Col([
                html.Div(id="vision-preview", className="mb-3"),
                dcc.Loading(html.Div(id="vision-output"))
            ], width=6)
        ])
    ], fluid=True, className="mt-4")


@callback(
    Output("vision-preview", "children"),
    Input("vision-upload", "contents"),
    State("vision-upload", "filename"),
    prevent_initial_call=False
)
def update_preview(contents, filename):
    if contents is None:
        return html.Div()
    return html.Div([
        html.H5(f"Preview: {filename}"),
        html.Img(src=contents, style={'maxWidth': '100%', 'maxHeight': '300px', 'borderRadius': '5px'})
    ])

from src.dash_app.app import background_callback_manager

@callback(
    Output("vision-output", "children"),
    Input("vision-submit-btn", "n_clicks"),
    State("vision-upload", "contents"),
    State("vision-prompt", "value"),
    background=True,
    manager=background_callback_manager,
    prevent_initial_call=False
)
def analyze_image(n_clicks, contents, prompt):
    if not contents:
        return dbc.Alert("Please upload an image first.", color="warning")
    if not prompt:
        return dbc.Alert("Please provide a prompt.", color="warning")
        
    try:
        if OpenAI is None:
            return dbc.Alert("OpenAI package is not installed. Install `openai` to enable Vision Quant image analysis.", color="warning")

        api_key = os.getenv("OPENAI_API_KEY", "")
        if not api_key:
            return dbc.Alert("OPENAI_API_KEY not set in environment.", color="danger")
            
        client = OpenAI(api_key=api_key)
        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": contents}}
                    ]
                }
            ],
            max_tokens=500
        )
        
        reply = response.choices[0].message.content
        
        return dbc.Alert([
            html.H4("Vision Agent Analysis", className="alert-heading"),
            html.P(f"User Prompt: {prompt}"),
            html.Hr(),
            html.P(reply)
        ], color="info")
        
    except Exception as e:
        return dbc.Alert(f"API Error: {str(e)}", color="danger")
