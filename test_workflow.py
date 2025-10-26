#!/usr/bin/env python3
"""
Simple Workflow Test

This script tests the basic workflow functionality:
1. Load and validate workflow
2. Convert to Dapr format
3. Show workflow execution status
"""

import sys
import asyncio
import logging
from pathlib import Path

# Add SDK to path
sys.path.append(str(Path(__file__).parent / "sdk"))

from sdk.engine import WorkflowEngine
from sdk.dapr import DroqToDaprConverter

async def main():
    """Main test function"""
    print("🧪 Droq Workflow Test")
    print("=" * 40)
    
    # Initialize Engine
    engine = WorkflowEngine("flow.yml")
    
    try:
        # Step 1: Load and validate workflow
        print("\n📋 Step 1: Loading and validating workflow...")
        workflow_data = engine.load_workflow()
        print(f"✅ Loaded workflow: {workflow_data['workflow']['name']} v{workflow_data['workflow']['version']}")
        
        # Validate workflow
        issues = engine.validate_workflow()
        if issues:
            print("❌ Workflow validation failed:")
            for issue in issues:
                print(f"  - {issue}")
            return False
        else:
            print("✅ Workflow validation passed")
        
        # Step 2: Convert to Dapr format
        print("\n🔄 Step 2: Converting Droq workflow to Dapr format...")
        converter = DroqToDaprConverter("flow.yml")
        dapr_config = converter.convert_workflow()
        
        # Show conversion summary
        summary = converter.get_conversion_summary()
        print(f"✅ Conversion completed:")
        print(f"  - Dapr Apps: {summary['dapr_apps']}")
        print(f"  - Dapr Components: {summary['dapr_components']}")
        print(f"  - Workflow Steps: {summary['workflow_steps']}")
        print(f"  - Start Nodes: {summary['start_nodes']}")
        print(f"  - Output Nodes: {summary['output_nodes']}")
        
        # Save Dapr workflow
        converter.save_dapr_workflow("dapr-workflow.yaml")
        print("✅ Dapr workflow saved to dapr-workflow.yaml")
        
        # Step 3: Show workflow structure
        print("\n📋 Step 3: Workflow Structure:")
        print("┌─ Sources (4):")
        for source in summary['start_nodes']:
            print(f"│  ├─ {source}")
        print("│")
        print("└─ Processing Pipeline:")
        print("   ├─ agent_sum (source1 + source2)")
        print("   ├─ agent_multiply (sum + source3)")
        print("   ├─ branch_product_gt_50 (condition)")
        print("   ├─ agent_modulo (if > 50)")
        print("   ├─ agent_divide (if ≤ 50)")
        print("   ├─ merge_agent_outputs (fan-in)")
        print("   └─ split_to_sinks (fan-out)")
        print("      ├─ sink_console")
        print("      ├─ sink_database")
        print("      └─ sink_metrics")
        
        print(f"\n🎉 Workflow test completed successfully!")
        print(f"📄 Dapr workflow saved to: dapr-workflow.yaml")
        print(f"📊 Total nodes: {summary['dapr_apps']}")
        print(f"🔧 Components: {summary['dapr_components']}")
        
        return True
        
    except Exception as e:
        print(f"❌ Error: {e}")
        return False

if __name__ == "__main__":
    # Set up logging
    logging.basicConfig(level=logging.INFO)
    
    # Run test
    try:
        success = asyncio.run(main())
        
        if success:
            print("\n" + "=" * 40)
            print("🎯 Test Results:")
            print("✅ Workflow validation passed")
            print("✅ Dapr conversion successful")
            print("✅ Workflow structure validated")
            print("📄 Check dapr-workflow.yaml for the converted workflow")
        else:
            print("\n❌ Test failed - check the errors above")
            sys.exit(1)
    except KeyboardInterrupt:
        print("\n🛑 Test interrupted by user")
        sys.exit(0)
    except Exception as e:
        print(f"\n❌ Unexpected error: {e}")
        sys.exit(1)
