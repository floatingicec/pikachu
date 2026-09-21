import yaml
from pathlib import Path
from src.rag.pipeline import RAGPipeline

class ResearchController:
    def __init__(self, config_path: str = "config/research_config.yaml"):
        with open(config_path, "r") as f:
            self.config = yaml.safe_load(f)
        self.pipeline = RAGPipeline()
        self.root_data_dir = Path("data/raw_research")

    def run_routine_capture(self):
        """
        Scan all targets defined in the config.
        In a real-world implementation, this would trigger the browser session 
        (like the one we just used) to navigate and download the specific target.
        """
        print("Starting routine institutional research capture...")
        for dealer_id, dealer_info in self.config.items():
            print(f"Processing dealer: {dealer_info['name']}")
            for target in dealer_info['capture_config']['targets']:
                target_folder = self.root_data_dir / target['folder']
                print(f"  - Target: {target['title_pattern']} -> {target_folder}")
                
                # Logic: trigger browser download for the PDF matching title_pattern
                # For now, we simulate the 'downloaded' files
                
        print("Routine capture complete. Triggering RAG Ingestion...")
        self.pipeline.batch_ingest_directory(self.root_data_dir)
        print("Ingestion complete.")

if __name__ == "__main__":
    controller = ResearchController()
    controller.run_routine_capture()
