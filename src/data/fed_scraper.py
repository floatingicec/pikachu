import logging
import requests
from bs4 import BeautifulSoup
from typing import Optional

logger = logging.getLogger(__name__)

# Fallback text from a recent real FOMC press release (e.g., January 31, 2024)
FALLBACK_STATEMENT = """
Recent indicators suggest that economic activity has been expanding at a solid pace. Job gains have moderated since early last year but remain strong, and the unemployment rate has remained low. Inflation has eased over the past year but remains elevated.

The Committee seeks to achieve maximum employment and inflation at the rate of 2 percent over the longer run. The Committee judges that the risks to achieving its employment and inflation goals are moving into better balance. The economic outlook is uncertain, and the Committee remains highly attentive to inflation risks.

In support of its goals, the Committee decided to maintain the target range for the federal funds rate at 5-1/4 to 5-1/2 percent. In considering any adjustments to the target range for the federal funds rate, the Committee will carefully assess incoming data, the evolving outlook, and the balance of risks. The Committee does not expect it will be appropriate to reduce the target range until it has gained greater confidence that inflation is moving sustainably toward 2 percent. In addition, the Committee will continue reducing its holdings of Treasury securities and agency debt and agency mortgage-backed securities, as described in its previously announced plans. The Committee is strongly committed to returning inflation to its 2 percent objective.

In assessing the appropriate stance of monetary policy, the Committee will continue to monitor the implications of incoming information for the economic outlook. The Committee would be prepared to adjust the stance of monetary policy as appropriate if risks emerge that could impede the attainment of the Committee's goals. The Committee's assessments will take into account a wide range of information, including readings on labor market conditions, inflation pressures and inflation expectations, and financial and international developments.
"""

def fetch_latest_fomc_statement() -> str:
    """
    Fetches the latest FOMC Press Release text from the Federal Reserve's website.
    Falls back to a static real statement if the request fails, timeouts, or parsing breaks.
    """
    url = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
    base_url = "https://www.federalreserve.gov"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
    }

    try:
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()

        soup = BeautifulSoup(response.content, "html.parser")
        
        # Find the first link to a press release (monetary policy statement)
        statement_link = None
        for a in soup.find_all('a', href=True):
            if '/newsevents/pressreleases/monetary' in a['href']:
                statement_link = a['href']
                break
                
        if not statement_link:
            logger.warning("Could not find a link to the latest FOMC statement. Using fallback.")
            return FALLBACK_STATEMENT.strip()

        statement_url = base_url + statement_link
        
        statement_response = requests.get(statement_url, headers=headers, timeout=10)
        statement_response.raise_for_status()
        
        statement_soup = BeautifulSoup(statement_response.content, "html.parser")
        
        # The text is typically within a div with id "article" or class "col-xs-12 col-sm-8 col-md-8"
        article_div = statement_soup.find("div", id="article")
        if not article_div:
            # Fallback class check for different layout
            article_div = statement_soup.find("div", class_="col-xs-12 col-sm-8 col-md-8")
            
        if article_div:
            paragraphs = article_div.find_all("p")
            text_parts = [p.get_text(strip=True) for p in paragraphs if p.get_text(strip=True)]
            # Filter out boilerplate like "For media inquiries..." or "Implementation Note"
            clean_text = "\n\n".join([
                t for t in text_parts 
                if "For media inquiries" not in t and "Implementation Note" not in t and "Board of Governors of the Federal Reserve System" not in t
            ])
            if clean_text:
                return clean_text
            
        logger.warning("Could not parse the FOMC statement text. Using fallback.")
        return FALLBACK_STATEMENT.strip()

    except requests.exceptions.RequestException as e:
        logger.error(f"Error fetching FOMC statement: {e}. Using fallback.")
        return FALLBACK_STATEMENT.strip()
    except Exception as e:
        logger.error(f"Unexpected error in fed scraper: {e}. Using fallback.")
        return FALLBACK_STATEMENT.strip()
