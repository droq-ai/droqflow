#!/usr/bin/env python3
"""
Split Operator Logic

Generic fan-out split operator for workflow engines.
"""

import json
import logging
from typing import Dict, List, Any, Optional


class SplitOperator:
    """Generic split operator for routing messages to multiple output streams"""
    
    def __init__(self):
        self.logger = logging.getLogger("split-operator")
        self.rules: List[Dict[str, Any]] = []
        self.broadcast_mode = True
        self.input_stream: str = ""
        self.output_streams: List[str] = []
    
    def configure(self, config: Dict[str, Any]):
        """Configure the operator from workflow definition"""
        self.broadcast_mode = config.get("broadcast_mode", True)
        self.rules = config.get("rules", [])
        
        self.logger.info(f"Split operator configured:")
        self.logger.info(f"  Rules: {len(self.rules)}")
        self.logger.info(f"  Broadcast mode: {self.broadcast_mode}")
    
    def set_streams(self, input_stream: str, output_streams: List[str]):
        """Set input and output streams"""
        self.input_stream = input_stream
        self.output_streams = output_streams
        
        self.logger.info(f"Streams configured:")
        self.logger.info(f"  Input stream: {input_stream}")
        self.logger.info(f"  Output streams: {len(output_streams)}")
    
    def split_message(self, data: Dict[str, Any]) -> List[str]:
        """Split message to target streams based on rules"""
        targets = []
        
        for rule in self.rules:
            if self.evaluate_rule(rule, data):
                target = rule.get("target", "")
                if target and target not in targets:
                    targets.append(target)
        
        # If no rules match and broadcast mode is enabled, send to all targets
        if not targets and self.broadcast_mode:
            targets = self.output_streams
        
        return targets
    
    def evaluate_rule(self, rule: Dict[str, Any], data: Dict[str, Any]) -> bool:
        """Evaluate a single rule condition"""
        try:
            condition = rule.get("condition", "true")
            self.logger.debug(f"Evaluating condition: {condition} with data: {data}")
            
            # Simple condition evaluation (in production, use proper expression engine like CEL)
            if condition == "true":
                return True
            elif condition == "false":
                return False
            elif condition.startswith("value >"):
                # Extract threshold from condition like "value > 50"
                threshold = float(condition.split(">")[1].strip())
                value = data.get("value", 0)
                return value > threshold
            elif condition.startswith("value <"):
                # Extract threshold from condition like "value < 100"
                threshold = float(condition.split("<")[1].strip())
                value = data.get("value", 0)
                return value < threshold
            elif condition.startswith("value >="):
                # Extract threshold from condition like "value >= 50"
                threshold = float(condition.split(">=")[1].strip())
                value = data.get("value", 0)
                return value >= threshold
            elif condition.startswith("value <="):
                # Extract threshold from condition like "value <= 100"
                threshold = float(condition.split("<=")[1].strip())
                value = data.get("value", 0)
                return value <= threshold
            elif "merged." in condition and ">" in condition:
                # Handle merged.field > threshold
                parts = condition.split(" > ")
                if len(parts) == 2:
                    field_path = parts[0].strip()
                    threshold = float(parts[1].strip())
                    value = self._get_nested_value(data, field_path)
                    return value is not None and value > threshold
            elif "!=" in condition:
                # Not equal condition
                parts = condition.split("!=")
                if len(parts) == 2:
                    field = parts[0].strip()
                    expected = parts[1].strip().strip('"\'')
                    actual = self._get_nested_value(data, field)
                    return actual != expected
            elif "==" in condition:
                # Equal condition
                parts = condition.split("==")
                if len(parts) == 2:
                    field = parts[0].strip()
                    expected = parts[1].strip().strip('"\'')
                    actual = self._get_nested_value(data, field)
                    return actual == expected
            else:
                # Complex condition - try to evaluate as Python expression (unsafe, use CEL in production)
                try:
                    # Replace field references with actual values
                    eval_condition = condition
                    # Handle nested field access
                    if "merged." in condition:
                        # Replace merged.field with actual nested value
                        import re
                        pattern = r'merged\.(\w+)'
                        matches = re.findall(pattern, condition)
                        for match in matches:
                            nested_value = self._get_nested_value(data, f"merged.{match}")
                            if nested_value is not None:
                                eval_condition = eval_condition.replace(f"merged.{match}", str(nested_value))
                    for key, value in data.items():
                        eval_condition = eval_condition.replace(f"data.{key}", str(value))
                        eval_condition = eval_condition.replace(key, str(value))
                    
                    # Evaluate the condition (DANGEROUS in production - use CEL instead)
                    return eval(eval_condition)
                except:
                    self.logger.warning(f"Could not evaluate complex condition: {condition}")
                    return False
                
        except Exception as e:
            self.logger.error(f"Error evaluating rule condition '{rule.get('condition', 'unknown')}': {e}")
            return False
    
    def _get_nested_value(self, data: Dict[str, Any], field_path: str) -> Any:
        """Get value from nested field path like 'merged.source4_value'"""
        try:
            parts = field_path.split('.')
            current = data
            
            for part in parts:
                if isinstance(current, dict):
                    current = current.get(part)
                else:
                    return None
                    
            return current
        except Exception:
            return None
    
    def process_message(self, data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Process a message and return list of routing decisions"""
        try:
            # Evaluate each rule
            matched_rules = []
            for rule in self.rules:
                if self.evaluate_rule(rule, data):
                    matched_rules.append(rule)
                    self.logger.info(f"Rule matched: {rule.get('description', 'Unknown rule')}")
            
            routing_decisions = []
            
            # Route to matched targets
            for rule in matched_rules:
                target = rule.get("target")
                if target and target in self.output_streams:
                    # Create output message
                    output_data = {
                        **data,
                        "timestamp": data.get("timestamp"),
                        "source": "split-operator",
                        "target": target,
                        "rule_description": rule.get("description", "Unknown rule"),
                        "matched_condition": rule.get("condition", "unknown")
                    }
                    
                    routing_decisions.append({
                        "target": target,
                        "data": output_data,
                        "rule": rule
                    })
                    
                    self.logger.info(f"Routed to {target}")
            
            # If no rules matched and broadcast mode is enabled, send to all targets
            if not matched_rules and self.broadcast_mode:
                self.logger.info("No rules matched, broadcasting to all targets")
                for target in self.output_streams:
                    output_data = {
                        **data,
                        "timestamp": data.get("timestamp"),
                        "source": "split-operator",
                        "target": target,
                        "broadcast": True
                    }
                    
                    routing_decisions.append({
                        "target": target,
                        "data": output_data,
                        "rule": {"description": "broadcast"}
                    })
            
            self.logger.info(f"Processed message with {len(matched_rules)} matched rules")
            return routing_decisions
            
        except Exception as e:
            self.logger.error(f"Error processing message: {e}")
            return []
