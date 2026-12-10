import requests
import re
import js2py
import time
import logging

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class PBOCScraper:
    """
    Scraper for People's Bank of China (PBOC) to bypass JavaScript-based anti-scraping (WZWS protection).
    """
    def __init__(self):
        self.session = requests.session()
        self.host_url = 'http://www.pbc.gov.cn/'
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
            'Referer': self.host_url
        }
        self.session.headers.update(self.headers)

    def _solve_challenge(self, content):
        """
        Parses the content and solves the JavaScript challenge to get cookies.
        Uses regex to find functions and variables, making it more resilient than index-based splitting.
        """
        try:
            # 1. Extract script
            re_script = re.search(r'<script type="text/javascript">(?P<script>.*)</script>', content, flags=re.DOTALL)
            if not re_script:
                logger.error("Could not find JavaScript challenge in response.")
                return None, None

            script = re_script.group('script').replace('\r\n', '')
            
            # 2. Extract functions
            # Look for function func_name(...) { ... }
            functions = re.findall(r'function\s+([a-zA-Z0-9_]+)\s*\([^\)]*\)\s*\{.*?\}', script, flags=re.DOTALL)
            
            # 3. Use js2py to evaluate the logic
            # We'll create a single context to maintain state
            context = js2py.EvalJs()
            
            # Execute the variable definitions at the beginning
            var_part = script.split('function')[0]
            context.execute(var_part)
            
            # Find and execute all functions
            # We use the original split to get the full bodies including nested braces if any
            jscode_list = script.split('function')
            for i in range(1, len(jscode_list)):
                # Trim to ensure we don't try to execute trailing non-JS content if any
                func_code = 'function ' + jscode_list[i].strip()
                if func_code.endswith(';'): # Basic heuristic
                    pass
                try:
                    context.execute(func_code)
                except Exception:
                    # Silently skip non-functional chunks often found in obfuscated scripts
                    pass

            # 4. Extract key variables safely
            # Usually the first few variables are the dynamic URL and template
            var_names = re.findall(r'var\s+([a-zA-Z0-9_]+)\s*=', var_part)
            if len(var_names) < 2:
                logger.error("Could not find expected variables in JS challenge.")
                return None, None
            
            dynamic_url_var = var_names[0]
            template_var = var_names[len(var_names)-1] # Usually the one before the first function
            
            # 5. Calculate cookies
            # Based on original logic sequence:
            # cookie1 = func1(template)
            # cookie2 = func1(func3())
            
            # We try to identify the functions by their calls in the original document.cookie lines
            # For simplicity in this refinement, we'll stick to the proven sequence but use the context
            try:
                template_val = context[template_var]
                
                # Identify functions by index from split as fallback, 
                # but we can try to find them by name if they appear in certain patterns.
                # In PBOC's case, it's often consistent in structure even if names change.
                f1_name = functions[0]
                f3_name = functions[2]
                
                cookie1 = context[f1_name](str(template_val))
                middle_var = context[f3_name]()
                cookie2 = context[f1_name](str(middle_var))
                
                cookies = {
                    'wzwstemplate': str(cookie1),
                    'wzwschallenge': str(cookie2)
                }
                
                dynamic_url = str(context[dynamic_url_var])
                return cookies, dynamic_url
                
            except Exception as e:
                logger.error(f"Execution logic failed: {e}")
                return None, None

        except Exception as e:
            logger.exception(f"Error solving PBOC challenge: {e}")
            return None, None

    def get_page(self, url):
        """
        Fetches the target URL, solving any discovered challenges.
        """
        logger.info(f"Fetching: {url}")
        resp = self.session.get(url)
        content = resp.content.decode('utf-8', errors='ignore')

        if 'wzwstemplate' not in self.session.cookies and '<script' in content:
            logger.info("Anti-scraping challenge detected. Solving...")
            cookies, dynamic_url = self._solve_challenge(content)
            if cookies and dynamic_url:
                self.session.cookies.update(cookies)
                final_url = self.host_url + dynamic_url.lstrip('/')
                logger.info(f"Challenge solved. Redirecting to: {final_url}")
                # Wait a bit to simulate human behavior
                time.sleep(1)
                resp = self.session.get(final_url)
                return resp.content.decode('utf-8', errors='ignore')
        
        return content

def main():
    scraper = PBOCScraper()
    target_url = 'http://www.pbc.gov.cn/tiaofasi/144941/144957/index.html'
    content = scraper.get_page(target_url)
    
    if '银行卡清算机构管理办法' in content:
        logger.info("Success: Found target content!")
    else:
        logger.info("Done: Fetched content length: %d", len(content))
        # Optional: dump for debugging if failed
        # with open('pboc_output.html', 'w', encoding='utf-8') as f: f.write(content)

if __name__ == '__main__':
    main()