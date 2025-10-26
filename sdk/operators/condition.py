#!/usr/bin/env python3
"""
Condition Operator Logic

Generic conditional routing operator for workflow engines.
"""

import json
import logging
from typing import Dict, List, Any, Optional


class ConditionOperator:
    """Generic condition operator for routing messages based on expressions"""
    
    def __init__(self):
        self.logger = logging.getLogger("condition-operator")
        self.expression = "value > 50.0"
        self.true_target = ""
        self.false_target = ""
        self.expression_language = "simple"
    
    def configure(self, config: Dict[str, Any]):
        """Configure the operator from workflow definition"""
        self.expression = config.get("expression", "value > 50.0")
        self.true_target = config.get("true_target", "")
        self.false_target = config.get("false_target", "")
        self.expression_language = config.get("expression_language", "simple")
        
        self.logger.info(f"Condition operator configured:")
        self.logger.info(f"  Expression: {self.expression}")
        self.logger.info(f"  True target: {self.true_target}")
        self.logger.info(f"  False target: {self.false_target}")
        self.logger.info(f"  Language: {self.expression_language}")
    
    def evaluate(self, data: Dict[str, Any]) -> str:
        """Evaluate condition and return target node"""
        result = self.evaluate_condition(data)
        return self.true_target if result else self.false_target
    
    def evaluate_condition(self, data: Dict[str, Any]) -> bool:
        """Evaluate the condition expression"""
        try:
            if self.expression_language == "simple":
                return self._evaluate_simple_expression(data)
            elif self.expression_language == "CEL":
                return self._evaluate_cel_expression(data)
            elif self.expression_language == "python":
                return self._evaluate_python_expression(data)
            else:
                self.logger.warning(f"Unknown expression language: {self.expression_language}")
                return self._evaluate_simple_expression(data)
                
        except Exception as e:
            self.logger.error(f"Error evaluating condition: {e}")
            return False
    
    def _evaluate_simple_expression(self, data: Dict[str, Any]) -> bool:
        """Evaluate simple expressions like 'value > 50'"""
        try:
            expression = self.expression.lower()
            
            # Handle common operators
            if "value >" in expression:
                threshold = float(expression.split(">")[1].strip())
                value = data.get("value", 0)
                return value > threshold
            elif "value <" in expression:
                threshold = float(expression.split("<")[1].strip())
                value = data.get("value", 0)
                return value < threshold
            elif "value >=" in expression:
                threshold = float(expression.split(">=")[1].strip())
                value = data.get("value", 0)
                return value >= threshold
            elif "value <=" in expression:
                threshold = float(expression.split("<=")[1].strip())
                value = data.get("value", 0)
                return value <= threshold
            elif "value ==" in expression:
                expected = expression.split("==")[1].strip().strip('"\'')
                value = data.get("value", 0)
                return str(value) == expected
            elif "value !=" in expression:
                expected = expression.split("!=")[1].strip().strip('"\'')
                value = data.get("value", 0)
                return str(value) != expected
            else:
                # Try to evaluate as a simple boolean expression
                return self._evaluate_boolean_expression(data)
                
        except Exception as e:
            self.logger.error(f"Error evaluating simple expression: {e}")
            return False
    
    def _evaluate_boolean_expression(self, data: Dict[str, Any]) -> bool:
        """Evaluate boolean expressions with field references"""
        try:
            # Replace field references with actual values
            eval_expression = self.expression
            for key, value in data.items():
                eval_expression = eval_expression.replace(f"data.{key}", str(value))
                eval_expression = eval_expression.replace(key, str(value))
            
            # Handle common boolean operations
            if " and " in eval_expression:
                parts = eval_expression.split(" and ")
                return all(self._evaluate_simple_expression({"value": part.strip()}) for part in parts)
            elif " or " in eval_expression:
                parts = eval_expression.split(" or ")
                return any(self._evaluate_simple_expression({"value": part.strip()}) for part in parts)
            else:
                # Single condition
                return self._evaluate_simple_expression(data)
                
        except Exception as e:
            self.logger.error(f"Error evaluating boolean expression: {e}")
            return False
    
    def _evaluate_cel_expression(self, data: Dict[str, Any]) -> bool:
        """Evaluate CEL (Common Expression Language) expressions"""
        # In production, use a proper CEL library like cel-python
        # For now, fall back to simple evaluation
        self.logger.warning("CEL evaluation not implemented, falling back to simple evaluation")
        return self._evaluate_simple_expression(data)
    
    def _evaluate_python_expression(self, data: Dict[str, Any]) -> bool:
        """Evaluate Python expressions (DANGEROUS - use only in trusted environments)"""
        try:
            # Replace field references with actual values
            eval_expression = self.expression
            for key, value in data.items():
                eval_expression = eval_expression.replace(f"data.{key}", str(value))
                eval_expression = eval_expression.replace(key, str(value))
            
            # Evaluate the expression (DANGEROUS in production)
            result = eval(eval_expression)
            return bool(result)
            
        except Exception as e:
            self.logger.error(f"Error evaluating Python expression: {e}")
            return False
    
    def process_message(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Process a message and return routing decision"""
        try:
            # Evaluate condition
            condition_result = self.evaluate_condition(data)
            
            # Create output message
            output_data = {
                "value": data.get("value"),
                "original_value": data.get("value"),
                "condition_result": condition_result,
                "condition_expression": self.expression,
                "timestamp": data.get("timestamp"),
                "source": "condition-operator"
            }
            
            # Determine target
            if condition_result:
                target = self.true_target
                output_data["target"] = target
                output_data["routing_decision"] = "true"
            else:
                target = self.false_target
                output_data["target"] = target
                output_data["routing_decision"] = "false"
            
            self.logger.info(f"Condition evaluation: {data.get('value')} -> {condition_result} -> {target}")
            
            return output_data
            
        except Exception as e:
            self.logger.error(f"Error processing message: {e}")
            return {"error": str(e), "target": None}
