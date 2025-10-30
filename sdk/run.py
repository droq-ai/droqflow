#!/usr/bin/env python3
"""
Deflow CLI - Decentralized Flow Workflow Builder

A unified CLI for building and managing Droq workflows from flow.yml files.

Usage:
    python run.py <command> [options]

Commands:
    build       Generate workflow artifacts from workflow.yml
    deploy      Deploy workflow to Kubernetes
    start       Start the workflow
    stop        Stop the workflow
    status      Check workflow status
    logs        View workflow logs
    clean       Remove workflow artifacts

Examples:
    python run.py build workflow.yml
    python run.py deploy
    python run.py start
    python run.py logs
"""

import os
import sys
import argparse
from pathlib import Path
from build import DroqWorkflowBuilder


def main():
    parser = argparse.ArgumentParser(
        description='Deflow - Decentralized Flow Workflow Builder',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s build flow.yml          # Generate workflow artifacts
  %(prog)s deploy                  # Deploy to Kubernetes
  %(prog)s start                    # Start the workflow
  %(prog)s logs                     # View logs
  %(prog)s status                   # Check status
  %(prog)s stop                     # Stop workflow
  %(prog)s clean                    # Clean up artifacts
        """
    )
    
    parser.add_argument('command', 
                       choices=['build', 'deploy', 'start', 'stop', 'status', 'logs', 'clean'],
                       help='Command to execute')
    
    parser.add_argument('flow_file', nargs='?', default='flow.yml',
                       help='Path to flow.yml file (default: flow.yml)')
    
    args = parser.parse_args()
    
    # Change to project root directory
    script_dir = Path(__file__).parent.parent
    os.chdir(script_dir)
    
    if args.command == 'build':
        build_workflow(args.flow_file)
    elif args.command == 'deploy':
        deploy_workflow()
    elif args.command == 'start':
        start_workflow()
    elif args.command == 'stop':
        stop_workflow()
    elif args.command == 'status':
        check_status()
    elif args.command == 'logs':
        view_logs()
    elif args.command == 'clean':
        clean_artifacts()


def build_workflow(flow_file: str):
    """Build workflow artifacts from flow.yml"""
    print(f"🔨 Building workflow from {flow_file}...")
    
    builder = DroqWorkflowBuilder(flow_file)
    builder.load_workflow()
    builder.generate_artifacts()
    
    print(f"✅ Workflow artifacts generated successfully!")
    print(f"📁 Location: {builder.artifacts_dir}")


def _discover_artifacts_dir() -> Path:
    base = Path("artifacts")
    if not base.exists():
        return base / "__not_found__"
    # Prefer a subdirectory that contains scripts/manage.sh
    candidates = [p for p in base.iterdir() if p.is_dir()]
    for p in candidates:
        if (p / "scripts" / "manage.sh").exists():
            return p
    # Fallback to newest directory that at least exists
    if candidates:
        return max(candidates, key=lambda p: p.stat().st_mtime)
    return base / "__not_found__"


def deploy_workflow():
    """Deploy workflow to Kubernetes"""
    print("🚀 Deploying workflow to Kubernetes...")
    
    artifacts_dir = _discover_artifacts_dir()
    if not artifacts_dir.exists():
        print("❌ Error: No workflow artifacts found. Run 'build' first.")
        sys.exit(1)
    
    script_path = artifacts_dir / "scripts" / "manage.sh"
    if not script_path.exists():
        print("❌ Error: Deployment script not found.")
        sys.exit(1)
    
    import subprocess
    result = subprocess.run(['bash', str(script_path), 'start'])
    sys.exit(result.returncode)


def start_workflow():
    """Start the workflow"""
    print("▶️  Starting workflow...")
    
    artifacts_dir = _discover_artifacts_dir()
    script_path = artifacts_dir / "scripts" / "manage.sh"
    
    # Change to scripts directory before running
    original_cwd = os.getcwd()
    scripts_dir = artifacts_dir / "scripts"
    os.chdir(scripts_dir)
    
    try:
        import subprocess
        result = subprocess.run(['bash', './manage.sh', 'start'])
        sys.exit(result.returncode)
    finally:
        os.chdir(original_cwd)


def stop_workflow():
    """Stop the workflow"""
    print("⏹️  Stopping workflow...")
    
    artifacts_dir = _discover_artifacts_dir()
    script_path = artifacts_dir / "scripts" / "manage.sh"
    
    import subprocess
    result = subprocess.run(['bash', str(script_path), 'stop'])
    sys.exit(result.returncode)


def check_status():
    """Check workflow status"""
    print("📊 Checking workflow status...")
    artifacts_dir = _discover_artifacts_dir()
    script_path = artifacts_dir / "scripts" / "manage.sh"
    if not script_path.exists():
        print("❌ Error: Deployment script not found.")
        sys.exit(1)
    import subprocess
    result = subprocess.run(['bash', str(script_path), 'status'])
    sys.exit(result.returncode)


def view_logs():
    """View workflow logs"""
    print("📋 Viewing workflow logs...")
    
    artifacts_dir = _discover_artifacts_dir()
    script_path = artifacts_dir / "scripts" / "manage.sh"
    
    import subprocess
    result = subprocess.run(['bash', str(script_path), 'monitor'])
    sys.exit(result.returncode)


def clean_artifacts():
    """Clean up workflow artifacts"""
    import shutil, subprocess, re
    artifacts_dir = Path("artifacts")
    # Try to discover namespace from generated scripts
    ns = None
    discovered = _discover_artifacts_dir()
    manage_sh = discovered / "scripts" / "manage.sh"
    if manage_sh.exists():
        try:
            content = manage_sh.read_text()
            m = re.search(r"^NAMESPACE=\"?\$\{?DROQ_NAMESPACE:?-(.*?)\}?\"?", content, re.M)
            if m:
                ns = m.group(1)
        except Exception:
            ns = None
    # Fallback common namespace
    for candidate in [ns, "droq-workflow"]:
        if candidate:
            try:
                subprocess.run(["kubectl", "delete", "namespace", candidate, "--ignore-not-found"], check=False)
            except Exception:
                pass
    if artifacts_dir.exists():
        shutil.rmtree(artifacts_dir)
        print("🧹 Cleaned up workflow artifacts.")
    else:
        print("✅ No artifacts to clean.")


if __name__ == '__main__':
    main()

