#!/usr/bin/env python3
"""
Droq Workflow Example with Docker Compose

This script demonstrates:
1. Load and validate a workflow from flow.yml
2. Start the workflow using Docker Compose (same as start-workflow.sh)
3. Monitor workflow execution
4. Show real-time status
"""

import sys
import asyncio
import logging
import subprocess
import time
from pathlib import Path

# Add SDK to path
sys.path.append(str(Path(__file__).parent / "sdk"))

from sdk.engine import WorkflowEngine


def run_command(cmd, check=True):
    """Run a shell command and return the result"""
    try:
        result = subprocess.run(cmd, shell=True, check=check, capture_output=True, text=True)
        return result.returncode == 0, result.stdout, result.stderr
    except subprocess.CalledProcessError as e:
        return False, e.stdout, e.stderr

def check_containers_running():
    """Check if workflow containers are running"""
    success, stdout, stderr = run_command("docker ps --filter 'name=droq-' --format 'table {{.Names}}\t{{.Status}}'")
    if success:
        lines = stdout.strip().split('\n')
        running_containers = [line for line in lines[1:] if 'Up' in line]  # Skip header
        return len(running_containers), running_containers
    return 0, []

def get_container_logs(container_name, lines=5):
    """Get logs from a specific container"""
    success, stdout, stderr = run_command(f"docker logs {container_name} --tail {lines}")
    if success:
        return stdout
    return stderr

async def main():
    """Main example function using Docker Compose (same as start-workflow.sh)"""
    print("🚀 Droq Workflow Example with Docker Compose")
    print("=" * 60)
    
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
        
        # Step 2: Start workflow using Docker Compose (same as start-workflow.sh)
        print("\n🚀 Step 2: Starting workflow using Docker Compose...")
        print("📋 This uses the same approach as start-workflow.sh")
        
        # Run the start-workflow.sh script
        success, stdout, stderr = run_command("./start-workflow.sh")
        if not success:
            print("❌ Failed to start workflow with Docker Compose")
            print(f"Error: {stderr}")
            return False
        
        print("✅ Workflow started with Docker Compose")
        
        # Step 3: Monitor workflow execution
        print("\n🔄 Step 3: Monitoring workflow execution...")
        
        # Wait a moment for containers to start
        print("⏳ Waiting for containers to start...")
        await asyncio.sleep(10)
        
        # Check container status
        container_count, running_containers = check_containers_running()
        print(f"📊 Found {container_count} running containers:")
        for container in running_containers:
            print(f"  - {container}")
        
        # Step 4: Show workflow execution flow
        print("\n📋 Workflow Execution Flow:")
        print("┌─ Phase 1: Sources (Parallel)")
        print("│  ├─ source1 → streams.droq.droq_stream_workflow.local.public.source.random-gen-1.out")
        print("│  ├─ source2 → streams.droq.droq_stream_workflow.local.public.source.random-gen-2.out") 
        print("│  ├─ source3 → streams.droq.droq_stream_workflow.local.private.source.random-gen-3.out")
        print("│  └─ source4 → streams.droq.droq_stream_workflow.remote.public.source.random-gen-4.out")
        print("│")
        print("└─ Phase 2: Processing")
        print("   ├─ agent_sum (source1 + source2) → streams.droq.droq_stream_workflow.local.public.agent.sum.out")
        print("   └─ agent_multiply (sum + source3) → streams.droq.droq_stream_workflow.local.private.agent.multiply.out")
        print("   │")
        print("   └─ Phase 3: Conditional Branching")
        print("      ├─ branch_product_gt_50 → condition check")
        print("      ├─ agent_modulo (if > 50) → streams.droq.droq_stream_workflow.local.public.agent.modulo.out")
        print("      └─ agent_divide (if ≤ 50) → streams.droq.droq_stream_workflow.local.private.agent.divide.out")
        print("      │")
        print("      └─ Phase 4: Fan-in & Fan-out")
        print("         ├─ merge_agent_outputs (modulo + divide + source4) → streams.droq.droq_stream_workflow.local.public.agent.merge.out")
        print("         └─ split_to_sinks → fan-out to sinks")
        print("            ├─ sink_console")
        print("            ├─ sink_database") 
        print("            └─ sink_metrics")
        
        print("\n" + "=" * 60)
        print("🎯 Droq Workflow Running with Docker Compose!")
        print("📊 Real-time signal monitoring active...")
        print("🔐 Encrypted signals with NATS JetStream")
        print("🏗️  Microservices orchestrated by Dapr")
        print("=" * 60)
        
        # Monitor workflow execution
        print("\n⏱️  Monitoring workflow execution for 60 seconds...")
        for i in range(60):
            await asyncio.sleep(1)
            container_count, running_containers = check_containers_running()
            
            # Show detailed status every 10 seconds
            if i % 10 == 0:
                print(f"  {i+1}/60 - Running containers: {container_count}")
                if container_count > 0:
                    print(f"    📊 Active containers: {[c.split()[0] for c in running_containers]}")
                    
                    # Show logs from key containers
                    if i == 0:  # Show logs once at the beginning
                        print("\n📋 Sample logs from workflow orchestrator:")
                        logs = get_container_logs("droq-workflow-orchestrator", 3)
                        print(f"  {logs}")
            else:
                print(f"  {i+1}/60 - Running containers: {container_count}")
        
        print(f"\n🎉 Workflow execution monitoring completed!")
        print("🛑 Stopping workflow...")
        
        # Stop the workflow using Docker Compose
        success, stdout, stderr = run_command("docker-compose -f docker-compose.workflow.yml down")
        if success:
            print("✅ Workflow stopped successfully")
        else:
            print(f"⚠️ Warning: Error stopping workflow: {stderr}")
        
        return True
        
    except KeyboardInterrupt:
        print("\n🛑 Stopping workflow...")
        run_command("docker-compose -f docker-compose.workflow.yml down")
        return True
    except Exception as e:
        print(f"❌ Error: {e}")
        return False


if __name__ == "__main__":
    # Set up logging
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    # Run main example with async support
    try:
        success = asyncio.run(main())
        
        if success:
            print("\n" + "=" * 60)
            print("🎯 Next Steps:")
            print("1. Check docker-compose.workflow.yml for the workflow configuration")
            print("2. Use './start-workflow.sh' to start the workflow manually")
            print("3. Use './manage-workflow.sh' to manage the workflow")
            print("4. Check NATS JetStream for encrypted signals")
            print("5. Monitor workflow execution with Docker logs")
        else:
            print("\n❌ Example failed - check the errors above")
            sys.exit(1)
    except KeyboardInterrupt:
        print("\n🛑 Example interrupted by user")
        sys.exit(0)
    except Exception as e:
        print(f"\n❌ Unexpected error: {e}")
        sys.exit(1)
