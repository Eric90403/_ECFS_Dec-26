from lib import config


def test_enrichment_paths():
    assert config.ENRICH_ROOT.name == "enrichment"
    assert config.GOLD_ROOT.name == "gold"
    assert config.docket_collection("25-110") == "fcc_25_110"
    assert config.docket_collection("MB.22-459") == "fcc_MB_22_459"
    assert config.LLM_MODEL == "qwen4-35b-a3b-fp8"