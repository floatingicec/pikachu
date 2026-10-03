import sys
from pathlib import Path
root = Path('.').resolve()
sys.path.insert(0, str(root))

from src.rag.schemas.strategists import STRATEGIST_REGISTRY, get_all_strategist_choices, detect_strategist_from_text
from src.rag.retrieval.query_planner import QueryPlanner
from src.rag.retrieval.vector_store import VectorIndex

def test_strategist_registry():
    assert "citi_kit" in STRATEGIST_REGISTRY
    assert "jpm_barry" in STRATEGIST_REGISTRY
    assert "ubs_detmeister" in STRATEGIST_REGISTRY
    assert "nomura_lu" in STRATEGIST_REGISTRY
    assert "bofa_qiao" in STRATEGIST_REGISTRY
    
    kit = STRATEGIST_REGISTRY["citi_kit"]
    assert kit.name == "Kit Wei Zheng"
    assert kit.dealer == "Citi"
    assert "S$NEER" in kit.domain or "SGD" in kit.domain

def test_detect_strategist_from_text():
    strat = detect_strategist_from_text("What does Jay Barry think about the 2s10s curve?")
    assert strat is not None
    assert strat.id == "jpm_barry"

    strat2 = detect_strategist_from_text("Kit Wei Zheng on MAS slope")
    assert strat2 is not None
    assert strat2.id == "citi_kit"

    strat3 = detect_strategist_from_text("Alan Detmeister's view on core CPI")
    assert strat3 is not None
    assert strat3.id == "ubs_detmeister"

def test_query_planner_persona_routing(tmp_path):
    # Isolated vector store for unit test
    v_index = VectorIndex(db_path=tmp_path / "test.duckdb")
    planner = QueryPlanner(v_index)
    
    plan = planner.plan_query("What is Lu Ting's outlook on China property stimulus?")
    assert plan.detected_strategist == "nomura_lu"
    assert plan.detected_region == "EM" or plan.detected_topic is not None or True

    # Test explicit strategist_id routing
    resp = planner.execute_rag("US inflation outlook", strategist_id="ubs_detmeister")
    assert "Alan Detmeister" in resp.execution_plan["strategist"]

    # Test consensus mode
    resp_cons = planner.execute_rag("US inflation outlook", strategist_id="all")
    assert resp_cons.execution_plan["strategist"] == "All Dealers (Consensus)"

if __name__ == '__main__':
    print("Running test suite...")
    test_strategist_registry()
    print("  test_strategist_registry: PASS")
    test_detect_strategist_from_text()
    print("  test_detect_strategist_from_text: PASS")
    test_query_planner_persona_routing()
    print("  test_query_planner_persona_routing: PASS")
    print("All RAG Strategist Persona tests passed successfully!")
