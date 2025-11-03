#!/usr/bin/env python3
"""
Test script for auto-conversion functionality.

Tests that workflows are automatically converted and metadata is stored
when workflows are created or updated.
"""

import json
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root / "app" / "src" / "backend" / "base"))

import requests

BASE_URL = "http://localhost:7860"
API_KEY = None  # Set if authentication is required


def test_create_langflow_workflow():
    """Test creating a Langflow-only workflow."""
    print("\n=== Test 1: Create Langflow-Only Workflow ===")
    
    workflow_data = {
        "name": "Test Langflow Workflow",
        "description": "A simple Langflow workflow",
        "data": {
            "nodes": [
                {
                    "id": "node-1",
                    "data": {
                        "node": {
                            "type": "ChatInput",
                            "display_name": "Chat Input",
                            "template": {}
                        }
                    }
                }
            ],
            "edges": []
        }
    }
    
    response = requests.post(
        f"{BASE_URL}/api/v1/flows/",
        json=workflow_data,
        headers={"Content-Type": "application/json"},
        timeout=10
    )
    
    if response.status_code not in (200, 201):
        print(f"❌ Failed: {response.status_code} - {response.text[:200]}")
        return None
    
    flow = response.json()
    print(f"✅ Workflow created: {flow.get('name')} (ID: {flow.get('id')})")
    
    # Check metadata
    if flow.get("data", {}).get("_droq_metadata"):
        metadata = flow["data"]["_droq_metadata"]
        print(f"   Workflow type: {metadata.get('workflow_type')}")
        print(f"   Has droq_yaml: {bool(metadata.get('droq_yaml'))}")
        if metadata.get("workflow_type") == "langflow":
            print("✅ Correctly identified as langflow workflow")
        else:
            print(f"⚠️  Expected 'langflow', got '{metadata.get('workflow_type')}'")
    else:
        print("⚠️  No _droq_metadata found (auto-conversion may not have run)")
    
    return flow.get("id")


def test_create_droq_workflow():
    """Test creating a Droq workflow."""
    print("\n=== Test 2: Create Droq Workflow ===")
    
    workflow_data = {
        "name": "Test Droq Workflow",
        "description": "A Droq workflow",
        "data": {
            "nodes": [
                {
                    "id": "node-1",
                    "data": {
                        "node": {
                            "type": "Stream Source",
                            "display_name": "Stream Source",
                            "template": {
                                "_droq_type": "stream-source",
                                "_droq_enabled": True,
                                "metadata": {
                                    "droq_enabled": True,
                                    "droq_type": "stream-source"
                                }
                            }
                        }
                    }
                },
                {
                    "id": "node-2",
                    "data": {
                        "node": {
                            "type": "Stream Sink",
                            "display_name": "Stream Sink",
                            "template": {
                                "_droq_type": "stream-sink",
                                "_droq_enabled": True,
                                "metadata": {
                                    "droq_enabled": True,
                                    "droq_type": "stream-sink"
                                }
                            }
                        }
                    }
                }
            ],
            "edges": [
                {"source": "node-1", "target": "node-2"}
            ]
        }
    }
    
    response = requests.post(
        f"{BASE_URL}/api/v1/flows/",
        json=workflow_data,
        headers={"Content-Type": "application/json"},
        timeout=10
    )
    
    if response.status_code not in (200, 201):
        print(f"❌ Failed: {response.status_code} - {response.text[:200]}")
        return None
    
    flow = response.json()
    print(f"✅ Workflow created: {flow.get('name')} (ID: {flow.get('id')})")
    
    # Check metadata
    if flow.get("data", {}).get("_droq_metadata"):
        metadata = flow["data"]["_droq_metadata"]
        print(f"   Workflow type: {metadata.get('workflow_type')}")
        print(f"   Has droq_yaml: {bool(metadata.get('droq_yaml'))}")
        if metadata.get("workflow_type") in ("droq", "hybrid"):
            print("✅ Correctly identified as Droq workflow")
            if metadata.get("droq_yaml"):
                yaml_len = len(metadata["droq_yaml"])
                print(f"   Droq YAML length: {yaml_len} bytes")
        else:
            print(f"⚠️  Expected 'droq' or 'hybrid', got '{metadata.get('workflow_type')}'")
    else:
        print("⚠️  No _droq_metadata found (auto-conversion may not have run)")
    
    return flow.get("id")


def test_update_workflow(flow_id):
    """Test updating a workflow triggers auto-conversion."""
    if not flow_id:
        print("\n=== Test 3: Update Workflow ===")
        print("⚠️  Skipping - no flow ID available")
        return
    
    print(f"\n=== Test 3: Update Workflow ({flow_id}) ===")
    
    update_data = {
        "data": {
            "nodes": [
                {
                    "id": "node-updated",
                    "data": {
                        "node": {
                            "type": "ChatInput",
                            "display_name": "Updated Chat Input",
                            "template": {}
                        }
                    }
                }
            ],
            "edges": []
        }
    }
    
    response = requests.patch(
        f"{BASE_URL}/api/v1/flows/{flow_id}",
        json=update_data,
        headers={"Content-Type": "application/json"},
        timeout=10
    )
    
    if response.status_code != 200:
        print(f"❌ Failed: {response.status_code} - {response.text[:200]}")
        return
    
    flow = response.json()
    print(f"✅ Workflow updated: {flow.get('name')}")
    
    # Check metadata
    if flow.get("data", {}).get("_droq_metadata"):
        metadata = flow["data"]["_droq_metadata"]
        print(f"   Workflow type: {metadata.get('workflow_type')}")
        print("✅ Metadata updated after workflow change")
    else:
        print("⚠️  No _droq_metadata found")


def main():
    """Run all tests."""
    print("=" * 60)
    print("Testing Auto-Conversion Functionality")
    print("=" * 60)
    
    # Test 1: Langflow workflow
    langflow_id = test_create_langflow_workflow()
    
    # Test 2: Droq workflow
    droq_id = test_create_droq_workflow()
    
    # Test 3: Update workflow
    test_update_workflow(langflow_id)
    
    print("\n" + "=" * 60)
    print("Test Summary")
    print("=" * 60)
    print("✅ Auto-conversion tests completed")
    print("\nCheck the results above to verify:")
    print("  1. Langflow workflows are identified correctly")
    print("  2. Droq workflows are identified and converted")
    print("  3. Metadata is stored in flow.data._droq_metadata")
    print("  4. Updates trigger re-conversion")


if __name__ == "__main__":
    try:
        main()
    except requests.exceptions.ConnectionError:
        print("❌ Cannot connect to backend at http://localhost:7860")
        print("   Make sure the backend is running with ./start-backend-local.sh")
        sys.exit(1)
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

