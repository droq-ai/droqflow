"""DFX Multiply Component - Wrapper for dfx.math.component.multiply.DFXMultiplyComponent.

This component acts as a proxy to the DFXMultiplyComponent running in the droq-math-executor-node.
It inherits from Component and uses the executor node for execution via the registry service.
"""

from typing import Any

from lfx.custom.custom_component.component import Component
from lfx.io import FloatInput, Output
from lfx.schema.data import Data


class DFXMultiplyComponent(Component):
    """Multiply two numbers and return the product.
    
    This component executes in the droq-math-executor-node via the registry service.
    It multiplies two floating-point numbers and returns the result as a Data object.
    """
    
    display_name = "DFX Multiply"
    description = "Multiply two numbers and return the product. Executes in droq-math-executor-node."
    icon = "Calculator"
    name = "DFXMultiply"
    documentation: str = "https://github.com/droq/droq-math-executor-node"
    
    inputs = [
        FloatInput(
            name="number1",
            display_name="First Number",
            info="The first number to multiply.",
            value=0.0,
        ),
        FloatInput(
            name="number2",
            display_name="Second Number",
            info="The second number to multiply.",
            value=0.0,
        ),
    ]
    
    outputs = [
        Output(
            display_name="Product",
            name="result",
            types=["Data"],
            method="multiply",
        ),
    ]
    
    def _serialize_for_executor(self) -> dict[str, Any]:
        """Override serialization to use the actual dfx component module path.
        
        This ensures the executor node loads the component from dfx.math.component.multiply
        instead of lfx.components.dfx.multiply.
        """
        # Get the base serialization
        serialized = super()._serialize_for_executor()
        
        # Override with the actual dfx component module path
        serialized["component_class"] = "DFXMultiplyComponent"
        serialized["component_module"] = "dfx.math.component.multiply"
        serialized["component_code"] = None  # No code needed - executor loads from module
        
        return serialized
    
    def build(self):
        """Return the multiply method for execution."""
        return self.multiply
    
    def multiply(self) -> Data:
        """Multiply two numbers and return the result.
        
        This method will be executed in the droq-math-executor-node via the executor API.
        The backend component.py will automatically route this to the correct executor node
        using the registry service.
        
        Returns:
            Data: Contains the product of the two numbers.
        """
        # This method will never be called locally - it's executed via executor node
        # The Component base class's _get_output_result will route to _execute_via_executor_api
        # which will discover the executor node via registry and execute there
        num1 = float(self.number1) if self.number1 is not None else 0.0
        num2 = float(self.number2) if self.number2 is not None else 0.0
        result = num1 * num2
        
        return Data(
            data={
                "result": result,
                "number1": num1,
                "number2": num2,
                "operation": "multiply",
            }
        )

