#!/usr/bin/env python3
"""
Custom Dapr Monitoring Dashboard for Standalone Mode
Shows all Dapr applications and components
"""

import json
import requests
import time
from flask import Flask, render_template_string, jsonify
import threading

app = Flask(__name__)

# Dapr sidecar ports (you can add more as needed)
DAPR_PORTS = {
    "droq-source1": 9001,
    "droq-source2": 11002,
    "droq-source3": 11003,
    "droq-source4": 11004,
    "droq-sum": 11005,
    "droq-mul": 11006,
    "droq-div": 11007,
    "droq-mod": 11008,
    "droq-sink_console": 11009,
    "droq-sink_database": 11010,
    "droq-sink_metrics": 11011,
    "droq-operator-condition": 11012,
    "droq-operator-merge": 11013,
    "droq-operator-split": 11014,
}

def get_dapr_metadata(port):
    """Get metadata from a Dapr sidecar"""
    try:
        response = requests.get(f"http://localhost:{port}/v1.0/metadata", timeout=2)
        if response.status_code == 200:
            return response.json()
    except:
        pass
    return None

def get_all_applications():
    """Get all running Dapr applications"""
    applications = []
    components = set()
    
    for app_name, port in DAPR_PORTS.items():
        metadata = get_dapr_metadata(port)
        if metadata:
            app_info = {
                "id": metadata.get("id", app_name),
                "port": port,
                "runtime_version": metadata.get("runtimeVersion", "unknown"),
                "status": "RUNNING",
                "components": metadata.get("components", []),
                "actor_runtime": metadata.get("actorRuntime", {}),
                "enabled_features": metadata.get("enabledFeatures", [])
            }
            applications.append(app_info)
            
            # Collect all unique components
            for comp in metadata.get("components", []):
                components.add(comp["name"])
    
    return applications, list(components)

@app.route('/')
def dashboard():
    """Main dashboard page"""
    template = """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Dapr Standalone Monitor</title>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>
            body { font-family: Arial, sans-serif; margin: 20px; background: #f5f5f5; }
            .container { max-width: 1200px; margin: 0 auto; }
            .header { background: #1976d2; color: white; padding: 20px; border-radius: 8px; margin-bottom: 20px; }
            .card { background: white; padding: 20px; margin: 10px 0; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }
            .app-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 20px; }
            .app-card { border-left: 4px solid #4caf50; }
            .component-list { display: flex; flex-wrap: wrap; gap: 8px; }
            .component { background: #e3f2fd; color: #1976d2; padding: 4px 8px; border-radius: 4px; font-size: 12px; }
            .status { color: #4caf50; font-weight: bold; }
            .refresh-btn { background: #1976d2; color: white; border: none; padding: 10px 20px; border-radius: 4px; cursor: pointer; }
            .refresh-btn:hover { background: #1565c0; }
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>🚀 Dapr Standalone Monitor</h1>
                <p>Real-time monitoring of Dapr applications and components</p>
                <button class="refresh-btn" onclick="location.reload()">🔄 Refresh</button>
            </div>
            
            <div class="card">
                <h2>📊 Overview</h2>
                <div id="overview">
                    <p><strong>Applications:</strong> <span id="app-count">Loading...</span></p>
                    <p><strong>Components:</strong> <span id="comp-count">Loading...</span></p>
                    <p><strong>Last Updated:</strong> <span id="last-updated">Loading...</span></p>
                </div>
            </div>
            
            <div class="card">
                <h2>🔧 Components</h2>
                <div id="components" class="component-list">Loading...</div>
            </div>
            
            <div class="card">
                <h2>📱 Applications</h2>
                <div id="applications" class="app-grid">Loading...</div>
            </div>
        </div>
        
        <script>
            function updateDashboard() {
                fetch('/api/data')
                    .then(response => response.json())
                    .then(data => {
                        document.getElementById('app-count').textContent = data.applications.length;
                        document.getElementById('comp-count').textContent = data.components.length;
                        document.getElementById('last-updated').textContent = new Date().toLocaleTimeString();
                        
                        // Update components
                        const compDiv = document.getElementById('components');
                        compDiv.innerHTML = data.components.map(comp => 
                            `<span class="component">${comp}</span>`
                        ).join('');
                        
                        // Update applications
                        const appDiv = document.getElementById('applications');
                        appDiv.innerHTML = data.applications.map(app => `
                            <div class="card app-card">
                                <h3>${app.id}</h3>
                                <p><strong>Port:</strong> ${app.port}</p>
                                <p><strong>Status:</strong> <span class="status">${app.status}</span></p>
                                <p><strong>Runtime:</strong> ${app.runtime_version}</p>
                                <p><strong>Components:</strong> ${app.components.length}</p>
                                <div class="component-list">
                                    ${app.components.map(comp => 
                                        `<span class="component">${comp.name}</span>`
                                    ).join('')}
                                </div>
                            </div>
                        `).join('');
                    })
                    .catch(error => {
                        console.error('Error:', error);
                        document.getElementById('overview').innerHTML = '<p style="color: red;">Error loading data</p>';
                    });
            }
            
            // Update dashboard every 5 seconds
            updateDashboard();
            setInterval(updateDashboard, 5000);
        </script>
    </body>
    </html>
    """
    return render_template_string(template)

@app.route('/api/data')
def api_data():
    """API endpoint for dashboard data"""
    applications, components = get_all_applications()
    return jsonify({
        "applications": applications,
        "components": components,
        "timestamp": time.time()
    })

@app.route('/api/applications')
def api_applications():
    """API endpoint for applications only"""
    applications, _ = get_all_applications()
    return jsonify(applications)

@app.route('/api/components')
def api_components():
    """API endpoint for components only"""
    _, components = get_all_applications()
    return jsonify(components)

if __name__ == '__main__':
    print("🚀 Starting Dapr Standalone Monitor...")
    print("📊 Dashboard: http://localhost:5000")
    print("🔧 API: http://localhost:5000/api/data")
    app.run(host='0.0.0.0', port=5000, debug=True)
