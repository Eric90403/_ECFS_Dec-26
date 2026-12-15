from lib import config


def test_enrichment_paths():
    assert config.ENRICH_ROOT.name == "enrichment"
    assert config.GOLD_ROOT.name == "gold"
    assert config.docket_collection("25-110") == "fcc_25_110_trx"
    assert config.docket_collection("MB.22-459") == "fcc_MB_22_459_trx"
    assert config.DOCS_COLLECTION == "fcc_docs_trx"
    assert config.EMBED_URL == "http://100.80.65.112:8003/v1/embeddings"
    assert config.RERANK_URL == "http://100.80.65.112:8004/v1/rerank"
    assert config.LLM_MODEL == "qwen4-35b-a3b-fp8-abliterated"