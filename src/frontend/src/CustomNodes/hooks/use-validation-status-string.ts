import { useEffect } from "react";
import type { VertexBuildTypeAPI } from "../../types/api";
import { isErrorLog } from "../../types/utils/typeCheckingUtils";

const useValidationStatusString = (
  validationStatus: VertexBuildTypeAPI | null,
  setValidationString: (value: any) => void,
) => {
  useEffect(() => {
    if (validationStatus && validationStatus.data?.outputs) {
      // if it is not a string turn it into a string
      let newValidationString = "";
      Object.values(validationStatus?.data?.outputs).forEach((output: any) => {
        // Try multiple ways to extract error message
        if (isErrorLog(output)) {
          newValidationString += `${output.message.errorMessage}\n`;
        } else if (output?.type === "error" && output?.message?.errorMessage) {
          // Fallback: handle error format that might not match isErrorLog exactly
          newValidationString += `${output.message.errorMessage}\n`;
        } else if (output?.message?.errorMessage) {
          // Another fallback: direct errorMessage access
          newValidationString += `${output.message.errorMessage}\n`;
        } else if (output?.type === "error" && output?.message) {
          // Additional fallback: message might be a string directly
          const msg = typeof output.message === "string" ? output.message : output.message?.errorMessage || "Error occurred";
          newValidationString += `${msg}\n`;
        } else if (output?.errorMessage) {
          // Direct errorMessage property
          newValidationString += `${output.errorMessage}\n`;
        }
      });
      const trimmed = newValidationString.trim();
      setValidationString(trimmed);
      
      // Debug logging to help diagnose why errors might not be showing
      if (validationStatus && !validationStatus.valid && !trimmed) {
        console.warn("[useValidationStatusString] Invalid status but no error message extracted:", {
          hasOutputs: !!validationStatus.data?.outputs,
          outputsKeys: validationStatus.data?.outputs ? Object.keys(validationStatus.data.outputs) : [],
          outputs: validationStatus.data?.outputs,
        });
      }
    } else if (validationStatus && !validationStatus.valid) {
      // If validationStatus is invalid but no outputs, set a generic error message
      setValidationString("Component execution failed");
    } else {
      setValidationString("");
    }
  }, [validationStatus, validationStatus?.data?.outputs, setValidationString]);
};

export default useValidationStatusString;
