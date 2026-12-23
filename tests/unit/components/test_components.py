import pytest
from unittest.mock import MagicMock
from engines.components.registry import ComponentRegistry

from engines.monitoring.connector_health import ConnectorHealthMonitor
from engines.nli.segment_classifier import SegmentClassifier

@pytest.fixture
def registry():
    return ComponentRegistry()

def test_connector_health_monitor_registration(registry):
    mock_engine = MagicMock()
    comp = ConnectorHealthMonitor(data_engine=mock_engine)
    res = registry.register(comp)
    assert res.success is True, f"Failed at {res.failed_gate}: {res.reason}"

def test_segment_classifier_registration(registry):
    comp = SegmentClassifier()
    res = registry.register(comp)
    assert res.success is True, f"Failed at {res.failed_gate}: {res.reason}"

def test_fingerprint_stability():
    """Verify that equivalent components have identical fingerprints and survive serialization roundtrips."""
    import json
    
    comp1 = SegmentClassifier()
    comp2 = SegmentClassifier()
    
    # 1. Two separate instances of same class must have identical fingerprints
    fp1 = comp1.compatibility_fingerprint
    fp2 = comp2.compatibility_fingerprint
    assert fp1 == fp2, "Fingerprints differ between identical instances"
    
    # 2. Serialize and Deserialize via JSON to ensure deterministic ordering holds
    # dump input and output schema model json_schemas
    in_schema_json = json.dumps(comp1.input_schema.model_json_schema())
    out_schema_json = json.dumps(comp1.output_schema.model_json_schema())
    
    # deserialize back to python dicts
    in_dict = json.loads(in_schema_json)
    out_dict = json.loads(out_schema_json)
    
    # Recreate fingerprint logic based on the dicts (which lose python internal ordering)
    import hashlib
    roundtrip = (
        json.dumps(in_dict, sort_keys=True) +
        json.dumps(out_dict, sort_keys=True)
    )
    fp_roundtrip = hashlib.sha256(roundtrip.encode()).hexdigest()[:16]
    
    assert fp1 == fp_roundtrip, "Fingerprint changed after JSON roundtrip serialization (ordering bug)"
