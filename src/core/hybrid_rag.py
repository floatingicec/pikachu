# -*- coding: utf-8 -*-
"""
Pikachu Quant Terminal - Hybrid Multimodal RAG Engine
Implements Two-Stage Retrieval -> Multimodal Zoom:
1. Ingests PDFs, extracts page-by-page Markdown text using MarkItDown.
2. Fits a scikit-learn TF-IDF index for fast local semantic retrieval.
3. Renders high-resolution PNG images of target pages using pypdfium2.
4. Packages text context + page image context for the Multimodal LLM (oneapi).
"""

import os
import sys
import logging
import numpy as np
import pandas as pd
from typing import List, Dict, Any, Tuple, Optional
import pypdfium2 as pdfium
from markitdown import MarkItDown
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import requests
import json

logger = logging.getLogger(__name__)

from pathlib import Path

# Ensure local project root is on sys.path (never prepend network mirrors)
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.append(str(_PROJECT_ROOT))

class HybridRAGEngine:
    """
    Hybrid RAG Engine that indices PDF reports and retrieves text-plus-visual pages.
    """
    def __init__(self, index_dir: Optional[str] = None):
        self.index_dir = index_dir or str(_PROJECT_ROOT / "json" / "knowledge_base")
        self.pdf_dir = os.getenv("PIKACHU_PDF_DIR", str(_PROJECT_ROOT / "data" / "pdfs"))
        os.makedirs(self.index_dir, exist_ok=True)
        
        self.vectorizer = TfidfVectorizer(stop_words='english')
        self.documents: List[Dict[str, Any]] = [] # Database of pages: {pdf_name, page_idx, text}
        self.tfidf_matrix = None
        
    def ingest_pdf(self, filename: str) -> bool:
        """
        Ingest a PDF page-by-page.
        Uses pypdfium2 to read page counts and MarkItDown to extract structured markdown per page.
        """
        pdf_path = os.path.join(self.pdf_dir, filename)
        if not os.path.exists(pdf_path):
            pdf_path = filename # Allow absolute path
            if not os.path.exists(pdf_path):
                return False
                
        try:
            doc = pdfium.PdfDocument(pdf_path)
            num_pages = len(doc)
            
            # Temporary single-page documents to feed markitdown
            markitdown = MarkItDown()
            
            print(f"Ingesting {os.path.basename(pdf_path)} ({num_pages} pages)...")
            
            for idx in range(num_pages):
                # Extract text using pdfplumber/pdfium directly for speed per page
                # markitdown.convert() can handle file-like objects or paths.
                # To get page-level text, we use pdfium's text page interface.
                page = doc[idx]
                text_page = page.get_textpage()
                text_content = text_page.get_text_bounded()
                
                # Strip excessive whitespaces
                text_content = " ".join(text_content.split())
                
                if len(text_content.strip()) > 50: # Only index pages with content
                    self.documents.append({
                        "pdf_path": pdf_path,
                        "pdf_name": os.path.basename(pdf_path),
                        "page_idx": idx,
                        "text": text_content
                    })
            return True
        except Exception as e:
            logger.error("Failed to ingest PDF %s: %s", filename, e)
            return False
            
    def build_index(self):
        """Build the TF-IDF matrix for fast retrieval."""
        if not self.documents:
            return
        corpus = [doc["text"] for doc in self.documents]
        self.tfidf_matrix = self.vectorizer.fit_transform(corpus)
        
    def retrieve(self, query: str, top_k: int = 2) -> List[Dict[str, Any]]:
        """
        Query the index and return top-k matching pages.
        """
        if self.tfidf_matrix is None or not self.documents:
            self.build_index()
            if self.tfidf_matrix is None:
                return []
                
        query_vec = self.vectorizer.transform([query])
        similarities = cosine_similarity(query_vec, self.tfidf_matrix).flatten()
        top_indices = np.argsort(similarities)[::-1][:top_k]
        
        results = []
        for idx in top_indices:
            if similarities[idx] > 0.05: # threshold
                results.append({
                    "pdf_path": self.documents[idx]["pdf_path"],
                    "pdf_name": self.documents[idx]["pdf_name"],
                    "page_idx": self.documents[idx]["page_idx"],
                    "text": self.documents[idx]["text"],
                    "score": float(similarities[idx])
                })
        return results

    def render_page_image(self, pdf_path: str, page_idx: int, save_path: str) -> Optional[str]:
        """
        Render a specific PDF page to a PNG image using pypdfium2.
        """
        try:
            doc = pdfium.PdfDocument(pdf_path)
            page = doc[page_idx]
            bitmap = page.render(scale=2) # Higher resolution
            pil_img = bitmap.to_pil()
            pil_img.save(save_path, "PNG")
            return save_path
        except Exception as e:
            logger.error("Failed to render page image: %s", e)
            return None

    def query_multimodal_api(self, query: str, retrieved_page: Dict[str, Any], api_key: str) -> str:
        """
        Sends the retrieved page text and page image to oneapi multimodal endpoint.
        """
        # Render page image to a temp location
        temp_img_path = os.path.join(self.index_dir, "temp_retrieved_page.png")
        self.render_page_image(retrieved_page["pdf_path"], retrieved_page["page_idx"], temp_img_path)
        
        # Base64 encode the image
        import base64
        with open(temp_img_path, "rb") as image_file:
            encoded_image = base64.b64encode(image_file.read()).decode('utf-8')
            
        headers = {
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {api_key}'
        }
        
        # Structure payload for multimodal vision model (OpenAI schema compatible)
        body = {
            'model': 'MiniMax-M3',
            'messages': [
                {
                    'role': 'system',
                    'content': (
                        "You are an institutional macro research analyst. Use both the text "
                        "and the provided image (which is a high-resolution render of the PDF page "
                        "containing relevant charts and figures) to answer the user's question. "
                        "Cite the document name and page number in your response."
                    )
                },
                {
                    'role': 'user',
                    'content': [
                        {
                            'type': 'text',
                            'text': f"Question: {query}\n\nRetrieved Text Context:\n{retrieved_page['text']}"
                        },
                        {
                            'type': 'image_url',
                            'image_url': {
                                'url': f"data:image/png;base64,{encoded_image}"
                            }
                        }
                    ]
                }
            ],
            'max_tokens': 1000
        }
        
        try:
            response = requests.post(
                'https://oneapi.rosematcha.cc/v1/chat/completions',
                headers=headers,
                json=body,
                timeout=60
            )
            if response.status_code == 200:
                result_json = response.json()
                return result_json['choices'][0]['message']['content']
            else:
                return f"API Error ({response.status_code}): {response.text}"
        except Exception as e:
            return f"API request failed: {e}"
