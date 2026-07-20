import logging
from pathlib import Path
from markitdown import MarkItDown

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {
    ".pdf":   "PDF Document",
    ".docx":  "Word Document",
    ".pptx":  "PowerPoint",
    ".xlsx":  "Excel Workbook",
    ".html":  "HTML Page",
    ".htm":   "HTML Page",
    ".csv":   "CSV Data",
    ".json":  "JSON Data",
    ".xml":   "XML Data",
    ".epub":  "EPUB eBook",
    ".zip":   "ZIP Archive",
    ".msg":   "Outlook Message",
    ".png":   "Image (PNG)",
    ".jpg":   "Image (JPEG)",
    ".jpeg":  "Image (JPEG)",
    ".gif":   "Image (GIF)",
    ".bmp":   "Image (BMP)",
    ".tiff":  "Image (TIFF)",
    ".tif":   "Image (TIFF)",
    ".webp":  "Image (WebP)",
    ".mp3":   "Audio (MP3)",
    ".wav":   "Audio (WAV)",
    ".m4a":   "Audio (M4A)",
    ".flac":  "Audio (FLAC)",
}

UPLOAD_EXTENSIONS = list(SUPPORTED_EXTENSIONS.keys())


class MarkItDownEngine:
    """
    Converts files to Markdown using Microsoft MarkItDown.
    Supports PDF, Office docs, HTML, CSV, JSON, XML, EPUB, images, audio, ZIP.
    Also supports URLs (web pages, YouTube).
    """

    def __init__(self):
        self._converter = MarkItDown()

    def convert_path(self, file_path: str) -> dict:
        """
        Convert a file at the given path to Markdown.

        Returns {'success': True, 'text': str, 'filename': str, 'ext': str}
        or {'success': False, 'error': str}.
        """
        path = Path(file_path)
        if not path.exists():
            return {'success': False, 'error': f'File not found: {file_path}'}

        try:
            result = self._converter.convert(str(path))
            return {
                'success': True,
                'text': result.text_content,
                'filename': path.name,
                'ext': path.suffix.lower(),
            }
        except Exception as e:
            logger.exception(f"MarkItDown conversion failed for {file_path}")
            return {'success': False, 'error': str(e)}

    def convert_stream(self, stream, filename: str) -> dict:
        """
        Convert a file from a file-like object (e.g. BytesIO from st.file_uploader).

        Returns {'success': True, 'text': str, 'filename': str, 'ext': str}
        or {'success': False, 'error': str}.
        """
        ext = Path(filename).suffix.lower()
        try:
            result = self._converter.convert(stream)
            return {
                'success': True,
                'text': result.text_content,
                'filename': filename,
                'ext': ext,
            }
        except Exception as e:
            logger.exception(f"MarkItDown conversion failed for stream {filename}")
            return {'success': False, 'error': str(e)}

    def convert_url(self, url: str) -> dict:
        """
        Convert a URL (web page or YouTube) to Markdown.

        Returns {'success': True, 'text': str, 'filename': str, 'ext': str}
        or {'success': False, 'error': str}.
        """
        try:
            result = self._converter.convert(url)
            return {
                'success': True,
                'text': result.text_content,
                'filename': url,
                'ext': '.url',
            }
        except Exception as e:
            logger.exception(f"MarkItDown URL conversion failed for {url}")
            return {'success': False, 'error': str(e)}

    def save_to_file(self, markdown_text: str, output_path: str) -> bool:
        """Save markdown text to a file."""
        try:
            Path(output_path).parent.mkdir(parents=True, exist_ok=True)
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(markdown_text)
            return True
        except Exception as e:
            logger.error(f"Failed to save markdown to {output_path}: {e}")
            return False
