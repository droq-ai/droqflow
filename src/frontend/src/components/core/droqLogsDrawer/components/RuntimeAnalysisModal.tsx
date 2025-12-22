import { useState, useCallback, useEffect, useMemo, useRef } from "react";
import { useGetFlow } from "@/controllers/API/queries/flows/use-get-flow";
import { useGetRuntimeOutput } from "@/controllers/API/queries/monitor/use-get-runtime-output";
import { useGetWorkflowErrors } from "@/controllers/API/queries/monitor/use-get-workflow-errors";
import { useAnalyzeWorkflow } from "@/controllers/API/queries/monitor/use-analyze-workflow";
import useFlowsManagerStore from "@/stores/flowsManagerStore";
import ForwardedIconComponent from "@/components/common/genericIconComponent";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
} from "@/components/ui/dialog";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

interface RuntimeAnalysisModalProps {
  open: boolean;
  setOpen: (open: boolean) => void;
  runtimeOutput: any;
  workflowName: string;
  workflowId: string;
  autoSelectError?: any; // Optional error to auto-select when opened
}

interface RunData {
  runId: string;
  outputs: any[];
  errors: any[];
  timestamp: string;
}

export default function RuntimeAnalysisModal({
  open,
  setOpen,
  runtimeOutput,
  workflowName,
  workflowId,
  autoSelectError,
}: RuntimeAnalysisModalProps) {
  const { mutateAsync: getFlow } = useGetFlow();
  const { mutateAsync: analyzeWorkflow } = useAnalyzeWorkflow();
  const currentFlow = useFlowsManagerStore((state) => state.currentFlow);
  const [selectedOutputs, setSelectedOutputs] = useState<Set<string>>(new Set());
  const [selectedErrors, setSelectedErrors] = useState<Set<string>>(new Set());
  const [expandedDetails, setExpandedDetails] = useState<Set<string>>(new Set());
  const [chatMessage, setChatMessage] = useState("");
  const [chatHistory, setChatHistory] = useState<Array<{ role: "user" | "assistant"; content: string }>>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [isLoadingFlow, setIsLoadingFlow] = useState(false);
  const [workflowData, setWorkflowData] = useState<any>(null);
  const chatHistoryRef = useRef<HTMLDivElement>(null);

  // Get the run_id (session_id) from the clicked runtime output or error
  // This is the single run we'll focus on
  const currentRunId = runtimeOutput?.session_id || runtimeOutput?.run_id || autoSelectError?.run_id || null;

  // Fetch outputs for THIS specific run only (same pattern as runtime drawer)
  const { 
    data: runtimeOutputData, 
    isLoading: isLoadingOutputs,
    error: runtimeOutputError 
  } = useGetRuntimeOutput(
    workflowId,
    currentRunId, // Focus on the specific run from the clicked output
    {
      enabled: open && !!workflowId && !!currentRunId,
    }
  );

  // Fetch errors for THIS specific run only
  const { data: errorsData } = useGetWorkflowErrors(
    workflowId,
    currentRunId, // Filter by this run's run_id
    null, // No execution_id filter
    {
      enabled: open && !!workflowId && !!currentRunId,
    }
  );

  // Prepare the single run's data
  const currentRun = useMemo(() => {
    if (!currentRunId) return null;
    
    return {
      runId: currentRunId,
      outputs: runtimeOutputData?.outputs || [],
      errors: errorsData?.errors || [],
      timestamp: runtimeOutputData?.outputs?.[0]?.timestamp || errorsData?.errors?.[0]?.created_at || new Date().toISOString(),
    };
  }, [currentRunId, runtimeOutputData, errorsData]);



  // Load workflow data when modal opens
  useEffect(() => {
    if (open && workflowId && !workflowData) {
      setIsLoadingFlow(true);
      getFlow({ id: workflowId, public: false })
        .then((flow) => {
          setWorkflowData(flow);
        })
        .catch((error) => {
          console.error("Error loading flow:", error);
        })
        .finally(() => {
          setIsLoadingFlow(false);
        });
    }
  }, [open, workflowId, workflowData, getFlow]);

  // Auto-select error when opened from errors panel
  useEffect(() => {
    if (open && autoSelectError && currentRun && currentRun.errors.length > 0) {
      // Find the matching error in currentRun.errors and auto-select it
      const matchingIndex = currentRun.errors.findIndex(
        (e: any) => e.component_id === autoSelectError.component_id && 
                    e.error_message === autoSelectError.error_message
      );
      
      if (matchingIndex !== -1) {
        const error = currentRun.errors[matchingIndex];
        const errorId = error.id || String(matchingIndex);
        setSelectedErrors(new Set([errorId]));
      } else if (autoSelectError.id) {
        // Use the original error id if no match found
        setSelectedErrors(new Set([autoSelectError.id]));
      } else {
        // If we have errors but couldn't match, select the first one
        const firstError = currentRun.errors[0];
        const errorId = firstError.id || "0";
        setSelectedErrors(new Set([errorId]));
      }
    }
  }, [open, autoSelectError, currentRun]);


  const toggleOutputSelection = (outputId: string) => {
    const newSelection = new Set(selectedOutputs);
    if (newSelection.has(outputId)) {
      newSelection.delete(outputId);
    } else {
      newSelection.add(outputId);
    }
    setSelectedOutputs(newSelection);
  };

  const toggleErrorSelection = (errorId: string) => {
    const newSelection = new Set(selectedErrors);
    if (newSelection.has(errorId)) {
      newSelection.delete(errorId);
    } else {
      newSelection.add(errorId);
    }
    setSelectedErrors(newSelection);
  };

  const toggleDetails = (itemId: string) => {
    const newExpanded = new Set(expandedDetails);
    if (newExpanded.has(itemId)) {
      newExpanded.delete(itemId);
    } else {
      newExpanded.add(itemId);
    }
    setExpandedDetails(newExpanded);
  };

  const formatStreamedData = (data: unknown): string => {
    if (data == null) return "";
    if (typeof data === "object") {
      try {
        return JSON.stringify(data, null, 2);
      } catch {
        return String(data);
      }
    }
    if (typeof data === "string") {
      const trimmed = data.trim();
      const looksLikeJson =
        (trimmed.startsWith("{") && trimmed.endsWith("}")) ||
        (trimmed.startsWith("[") && trimmed.endsWith("]"));
      if (looksLikeJson) {
        try {
          const parsed = JSON.parse(trimmed);
          return JSON.stringify(parsed, null, 2);
        } catch {
          // Fall through
        }
      }
      return data;
    }
    return String(data);
  };

  const prepareContext = useCallback(() => {
    if (!currentRun || !workflowData) return null;

    // Get selected outputs from the current run
    const selectedOutputsData = selectedOutputs.size > 0
      ? currentRun.outputs.filter((output) =>
          selectedOutputs.has(output.id || String(output.timestamp))
        )
      : currentRun.outputs; // Use all outputs from current run if none selected

    // Format workflow metadata with detailed component information
    const nodes = workflowData?.data?.nodes || [];
    const edges = workflowData?.data?.edges || [];
    
    // Build component execution order based on edges
    const componentOrder: string[] = [];
    const processedNodes = new Set<string>();
    
    // Find entry nodes (nodes with no incoming edges)
    const entryNodes = nodes.filter((node: any) => {
      return !edges.some((edge: any) => edge.target === node.id);
    });
    
    // Simple BFS to determine execution order
    const queue = [...entryNodes.map((n: any) => n.id)];
    while (queue.length > 0) {
      const nodeId = queue.shift()!;
      if (processedNodes.has(nodeId)) continue;
      processedNodes.add(nodeId);
      componentOrder.push(nodeId);
      
      // Add connected nodes
      edges
        .filter((edge: any) => edge.source === nodeId)
        .forEach((edge: any) => {
          if (!processedNodes.has(edge.target)) {
            queue.push(edge.target);
          }
        });
    }
    
    // Add any remaining nodes
    nodes.forEach((node: any) => {
      if (!processedNodes.has(node.id)) {
        componentOrder.push(node.id);
      }
    });
    
    // Build component details with their order and connections
    const componentDetails = componentOrder.map((nodeId, index) => {
      const node = nodes.find((n: any) => n.id === nodeId);
      const incomingEdges = edges.filter((e: any) => e.target === nodeId);
      const outgoingEdges = edges.filter((e: any) => nodeId && e.source === nodeId);
      
      return {
        order: index + 1,
        id: nodeId,
        type: node?.type || node?.data?.type || 'unknown',
        name: node?.data?.node?.display_name || node?.data?.node?.name || nodeId,
        description: node?.data?.node?.description || '',
        inputs: incomingEdges.map((e: any) => ({
          from: e.source,
          sourceHandle: e.sourceHandle,
        })),
        outputs: outgoingEdges.map((e: any) => ({
          to: e.target,
          targetHandle: e.targetHandle,
        })),
        configuration: node?.data?.node?.template || {},
      };
    });
    
    const workflowMetadata = {
      name: workflowName,
      id: workflowId,
      componentCount: nodes.length,
      executionOrder: componentOrder,
      components: componentDetails,
      edges: edges.map((e: any) => ({
        from: e.source,
        to: e.target,
        sourceHandle: e.sourceHandle,
        targetHandle: e.targetHandle,
      })),
    };

    // Format selected outputs
    const formattedOutputs = selectedOutputsData.map((output) => ({
      component_id: output.component_id,
      timestamp: output.timestamp,
      data: output.data,
      text: output.text,
      formatted_data: formatStreamedData(output.data || output.text),
    }));

    // Get selected errors
    const selectedErrorsData = selectedErrors.size > 0
      ? currentRun.errors.filter((error, idx) =>
          selectedErrors.has(error.id || String(idx))
        )
      : currentRun.errors; // Use all errors if none selected

    // Format errors
    const formattedErrors = selectedErrorsData.map((error) => ({
      component_id: error.component_id,
      error_type: error.error_type,
      error_message: error.error_message,
      error_details: error.error_details,
      timestamp: error.created_at,
    }));

    return {
      workflowMetadata,
      selectedOutputs: formattedOutputs,
      previousComponentItems: [], // Removed - focus on current run only
      errors: formattedErrors,
    };
  }, [currentRun, selectedOutputs, selectedErrors, workflowData, workflowName, workflowId]);

  // Auto-scroll to bottom when chat history or loading state changes
  useEffect(() => {
    if (chatHistoryRef.current) {
      chatHistoryRef.current.scrollTo({
        top: chatHistoryRef.current.scrollHeight,
        behavior: "smooth",
      });
    }
  }, [chatHistory, isLoading]);

  const sendMessage = async () => {
    if (!chatMessage.trim() || !currentRun) return;

    const context = prepareContext();
    if (!context) return;

    // Store the message before clearing it
    const userMessage = chatMessage.trim();
    
    setIsLoading(true);

    // Add user message to chat
    setChatHistory((prev) => [...prev, { role: "user", content: userMessage }]);
    setChatMessage("");

    try {
      // Call OpenAI analysis API
      const analysisResponse = await analyzeWorkflow({
        workflow_metadata: context.workflowMetadata,
        selected_outputs: context.selectedOutputs,
        errors: context.errors,
        user_query: userMessage,
      });

      console.log("[RuntimeAnalysisModal] OpenAI analysis response received:", analysisResponse);

      // Add AI response to chat
      setChatHistory((prev) => [
        ...prev,
        {
          role: "assistant",
          content: analysisResponse.analysis,
        },
      ]);
    } catch (error: any) {
      console.error("[RuntimeAnalysisModal] Error analyzing workflow:", error);
      
      // Extract error message
      let errorMessage = "Unknown error";
      if (error?.response?.data?.detail) {
        errorMessage = error.response.data.detail;
      } else if (error?.message) {
        errorMessage = error.message;
      } else if (typeof error === "string") {
        errorMessage = error;
      }
      
      // Add error message to chat
      setChatHistory((prev) => [
        ...prev,
        {
          role: "assistant",
          content: `Sorry, I encountered an error while analyzing the workflow:\n\n**Error:** ${errorMessage}\n\nPlease check:\n- That the OpenAI API key is configured correctly\n- That the backend service is running\n- Your network connection\n\nPlease try again.`,
        },
      ]);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent 
        className="max-w-[95vw] w-full h-[90vh] max-h-[90vh] flex flex-col p-0 border-2 border-primary/20 shadow-2xl" 
        {...({ hideCloseButton: true } as any)}
      >
        {/* Header */}
        <div className="px-6 py-4 border-b-2 border-primary/30 bg-gradient-to-r from-background via-muted/30 to-background flex items-center justify-between backdrop-blur-sm">
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-lg bg-primary/10 border border-primary/20">
              <ForwardedIconComponent name="Sparkles" className="h-5 w-5 text-primary" />
            </div>
            <div className="flex flex-col">
              <h2 className="text-lg font-bold tracking-tight">Stream Analyser</h2>
              {currentRunId && (
                <span className="text-xs text-muted-foreground font-mono mt-0.5">
                  Run ID: {currentRunId.slice(0, 8)}...
                </span>
              )}
            </div>
          </div>
          <Button variant="ghost" size="sm" onClick={() => setOpen(false)} className="hover:bg-destructive/10 hover:text-destructive">
            <ForwardedIconComponent name="X" className="h-4 w-4" />
          </Button>
        </div>

        {/* Main Content Area - Focused on Single Run */}
        <div className="flex-1 flex flex-col overflow-hidden">
          {isLoadingFlow ? (
            <div className="flex items-center justify-center h-full">
              <ForwardedIconComponent name="Loader2" className="h-6 w-6 animate-spin" />
              <span className="ml-2">Loading workflow context...</span>
            </div>
          ) : isLoadingOutputs ? (
            <div className="flex items-center justify-center h-full">
              <ForwardedIconComponent name="Loader2" className="h-6 w-6 animate-spin" />
              <span className="ml-2">Loading run data...</span>
            </div>
          ) : !currentRunId ? (
            <div className="flex items-center justify-center h-full text-muted-foreground">
              <div className="text-center">
                <ForwardedIconComponent name="AlertCircle" className="h-8 w-8 mx-auto mb-2 opacity-50" />
                <p>No run data available</p>
                <p className="text-xs mt-2">Click "Analyse with AI" from a runtime output to analyze a specific run</p>
              </div>
            </div>
          ) : currentRun ? (
            <div className="flex flex-1 overflow-hidden">
              {/* Left Sidebar - Component Errors and Outputs */}
              <div className="w-80 border-r-2 border-primary/20 bg-gradient-to-b from-background to-muted/20 flex flex-col">
                <div className="flex-1 overflow-y-auto p-4 space-y-6">
                  {/* Component Errors - Shown first */}
                  <div>
                    <div className="flex items-center gap-2 mb-3 px-2">
                      <ForwardedIconComponent name="AlertCircle" className="h-4 w-4 text-destructive" />
                      <h3 className="text-sm font-bold text-foreground uppercase tracking-wide">
                        Component Errors
                      </h3>
                      <span className="ml-auto text-xs font-semibold text-destructive bg-destructive/10 px-2 py-0.5 rounded-full">
                        {currentRun.errors.length}
                      </span>
                    </div>
                    {currentRun.errors.length === 0 ? (
                      <div className="text-xs text-muted-foreground p-4 text-center bg-muted/30 rounded-lg border border-dashed border-muted-foreground/20">
                        <ForwardedIconComponent name="CheckCircle2" className="h-5 w-5 mx-auto mb-2 text-green-500 opacity-50" />
                        No errors found
                      </div>
                    ) : (
                      <div className="space-y-2">
                        {currentRun.errors.map((error, idx) => {
                          const errorId = error.id || String(idx);
                          const isSelected = selectedErrors.has(errorId);
                          return (
                            <div
                              key={errorId}
                              className={`p-3 rounded-lg cursor-pointer transition-all ${
                                isSelected 
                                  ? "bg-destructive/15 border-2 border-destructive shadow-lg ring-2 ring-destructive/20" 
                                  : "bg-background/50 hover:bg-destructive/5 border border-destructive/30 hover:border-destructive/50 hover:shadow-md"
                              }`}
                              onClick={() => toggleErrorSelection(errorId)}
                            >
                              <div className="flex items-start gap-3">
                                <Checkbox
                                  checked={isSelected}
                                  onCheckedChange={() => toggleErrorSelection(errorId)}
                                  onClick={(e) => e.stopPropagation()}
                                  className="mt-0.5"
                                />
                                <div className="flex-1 min-w-0">
                                  <div className="text-sm font-semibold text-destructive truncate mb-1">
                                    {error.component_id || "Unknown Component"}
                                  </div>
                                  <div className="text-xs text-muted-foreground line-clamp-2 leading-relaxed">
                                    {error.error_message || error.error_type}
                                  </div>
                                </div>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  {/* Component Outputs */}
                  <div>
                    <div className="flex items-center gap-2 mb-3 px-2">
                      <ForwardedIconComponent name="FileText" className="h-4 w-4 text-primary" />
                      <h3 className="text-sm font-bold text-foreground uppercase tracking-wide">
                        Component Outputs
                      </h3>
                      <span className="ml-auto text-xs font-semibold text-primary bg-primary/10 px-2 py-0.5 rounded-full">
                        {currentRun.outputs.length}
                      </span>
                    </div>
                    {currentRun.outputs.length === 0 ? (
                      <div className="text-xs text-muted-foreground p-4 text-center bg-muted/30 rounded-lg border border-dashed border-muted-foreground/20">
                        <ForwardedIconComponent name="FileX" className="h-5 w-5 mx-auto mb-2 text-muted-foreground opacity-50" />
                        No outputs available
                      </div>
                    ) : (
                      <div className="space-y-2">
                        {currentRun.outputs.map((output, idx) => {
                          const outputId = output.id || String(output.timestamp || idx);
                          const isSelected = selectedOutputs.has(outputId);
                          return (
                            <div
                              key={outputId}
                              className={`p-3 rounded-lg cursor-pointer transition-all ${
                                isSelected 
                                  ? "bg-primary/10 border-2 border-primary shadow-lg ring-2 ring-primary/20" 
                                  : "bg-background/50 hover:bg-primary/5 border border-border/50 hover:border-primary/30 hover:shadow-md"
                              }`}
                              onClick={() => toggleOutputSelection(outputId)}
                            >
                              <div className="flex items-start gap-3">
                                <Checkbox
                                  checked={isSelected}
                                  onCheckedChange={() => toggleOutputSelection(outputId)}
                                  onClick={(e) => e.stopPropagation()}
                                  className="mt-0.5"
                                />
                                <div className="flex-1 min-w-0">
                                  <div className="text-sm font-semibold text-foreground truncate mb-1">
                                    {output.component_id || output.sender_name || `Output ${idx + 1}`}
                                  </div>
                                  {output.timestamp && (
                                    <div className="text-xs text-muted-foreground font-mono">
                                      {new Date(output.timestamp).toLocaleString()}
                                    </div>
                                  )}
                                </div>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                </div>
              </div>

              {/* Main Content Area */}
              <div className="flex-1 flex flex-col overflow-hidden">
                {/* Selected Items Header */}
                {(selectedOutputs.size > 0 || selectedErrors.size > 0) && (
                  <div className="border-b-2 border-primary/20 bg-gradient-to-r from-primary/5 via-background to-primary/5 p-4 shadow-sm">
                    <div className="flex items-center justify-between mb-3">
                      <div className="flex items-center gap-2">
                        <ForwardedIconComponent name="CheckCircle2" className="h-4 w-4 text-primary" />
                        <h3 className="text-sm font-bold text-foreground">
                          Selected for Analysis
                        </h3>
                        <span className="text-xs font-semibold text-primary bg-primary/15 px-2 py-0.5 rounded-full">
                          {selectedOutputs.size + selectedErrors.size}
                        </span>
                      </div>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {/* Selected Outputs */}
                      {currentRun.outputs
                        .filter((output, idx) => {
                          const outputId = output.id || String(output.timestamp || idx);
                          return selectedOutputs.has(outputId);
                        })
                        .map((output, idx) => {
                          const outputId = output.id || String(output.timestamp || idx);
                          const isExpanded = expandedDetails.has(`output-${outputId}`);
                          return (
                            <div
                              key={`output-${outputId}`}
                              className="flex items-center gap-2 px-3 py-2 rounded-lg bg-primary/10 border border-primary/30 shadow-sm hover:shadow-md transition-all text-xs relative group"
                            >
                              <ForwardedIconComponent name="CheckCircle2" className="h-3.5 w-3.5 text-primary flex-shrink-0" />
                              <span className="font-semibold truncate max-w-[150px] text-foreground">
                                {output.component_id || output.sender_name || `Output ${idx + 1}`}
                              </span>
                              <Button
                                variant="ghost"
                                size="sm"
                                className="h-4 w-4 p-0"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  toggleDetails(`output-${outputId}`);
                                }}
                              >
                                <ForwardedIconComponent 
                                  name={isExpanded ? "ChevronUp" : "ChevronDown"} 
                                  className="h-3 w-3" 
                                />
                              </Button>
                              {isExpanded && (
                                <div className="absolute top-full left-0 mt-1 z-50 bg-background border rounded-md shadow-lg p-3 max-w-md max-h-96 overflow-auto">
                                  <div className="text-xs font-semibold mb-1">Details</div>
                                  <div className="text-xs text-muted-foreground mb-2">
                                    {output.timestamp && new Date(output.timestamp).toLocaleString()}
                                  </div>
                                  <pre className="text-xs whitespace-pre-wrap bg-muted p-2 rounded max-h-80 overflow-auto">
                                    {formatStreamedData(output.data || output.text)}
                                  </pre>
                                </div>
                              )}
                            </div>
                          );
                        })}
                      
                      {/* Selected Errors */}
                      {currentRun.errors
                        .filter((error, idx) => {
                          const errorId = error.id || String(idx);
                          return selectedErrors.has(errorId);
                        })
                        .map((error, idx) => {
                          const errorId = error.id || String(idx);
                          const isExpanded = expandedDetails.has(`error-${errorId}`);
                          return (
                            <div
                              key={`error-${errorId}`}
                              className="flex items-center gap-2 px-3 py-2 rounded-lg bg-destructive/10 border border-destructive/30 shadow-sm hover:shadow-md transition-all text-xs relative group"
                            >
                              <ForwardedIconComponent name="AlertCircle" className="h-3.5 w-3.5 text-destructive flex-shrink-0" />
                              <span className="font-semibold truncate max-w-[150px] text-destructive">
                                {error.component_id || "Unknown"}
                              </span>
                              <Button
                                variant="ghost"
                                size="sm"
                                className="h-4 w-4 p-0"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  toggleDetails(`error-${errorId}`);
                                }}
                              >
                                <ForwardedIconComponent 
                                  name={isExpanded ? "ChevronUp" : "ChevronDown"} 
                                  className="h-3 w-3" 
                                />
                              </Button>
                              {isExpanded && (
                                <div className="absolute top-full left-0 mt-1 z-50 bg-background border-2 border-destructive/30 rounded-md shadow-xl p-3 max-w-md max-h-96 overflow-auto">
                                  <div className="text-xs font-semibold mb-1 text-destructive">Error Details</div>
                                  <div className="text-xs text-muted-foreground mb-2">
                                    {error.created_at && new Date(error.created_at).toLocaleString()}
                                  </div>
                                  <div className="text-xs space-y-1">
                                    <div><span className="font-semibold">Type:</span> {error.error_type || "N/A"}</div>
                                    <div><span className="font-semibold">Message:</span> {error.error_message}</div>
                                    {error.error_details && (
                                      <div>
                                        <span className="font-semibold">Details:</span>
                                        <pre className="text-xs whitespace-pre-wrap bg-muted p-2 rounded mt-1">
                                          {JSON.stringify(error.error_details, null, 2)}
                                        </pre>
                                      </div>
                                    )}
                                  </div>
                                </div>
                              )}
                            </div>
                          );
                        })}
                    </div>
                  </div>
                )}

                {/* Chat Interface */}
                <div className="flex flex-col border-t-2 border-primary/20 flex-1 overflow-hidden">
                  {/* Chat History */}
                  <div 
                    ref={chatHistoryRef}
                    className="flex-1 overflow-y-auto p-4 space-y-4 min-h-[200px]"
                  >
                    {chatHistory.length === 0 ? (
                      <div className="flex flex-col items-center justify-center h-full text-center py-12 px-4">
                        <div className="p-4 rounded-full bg-primary/10 border border-primary/20 mb-4">
                          <ForwardedIconComponent name="Sparkles" className="h-8 w-8 text-primary" />
                        </div>
                        <h3 className="text-lg font-semibold text-foreground mb-2">
                          {selectedOutputs.size === 0 && selectedErrors.size === 0
                            ? "Ready to Analyze"
                            : "Start AI Analysis"}
                        </h3>
                        <p className="text-sm text-muted-foreground max-w-md leading-relaxed">
                          {selectedOutputs.size === 0 && selectedErrors.size === 0
                            ? "Select outputs or errors from the sidebar, then send a message to begin analysis"
                            : "Send a message to start analyzing the selected items"}
                        </p>
                      </div>
                    ) : (
                      chatHistory.map((msg, idx) => (
                        <div
                          key={idx}
                          className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"} mb-4`}
                        >
                          <div
                            className={`max-w-[80%] rounded-xl p-4 shadow-md ${
                              msg.role === "user"
                                ? "bg-gradient-to-br from-primary to-primary/90 text-primary-foreground border border-primary/20"
                                : "bg-muted/80 border border-border/50 backdrop-blur-sm"
                            }`}
                          >
                            {msg.role === "assistant" ? (
                              <div className="text-sm prose prose-sm dark:prose-invert max-w-none prose-headings:mt-3 prose-headings:mb-2 prose-p:my-1 prose-ul:my-1 prose-ol:my-1 prose-li:my-0.5 prose-code:bg-background prose-code:px-1 prose-code:py-0.5 prose-code:rounded prose-pre:bg-background prose-pre:p-2 prose-pre:rounded">
                                <ReactMarkdown remarkPlugins={[remarkGfm]}>
                                  {msg.content}
                                </ReactMarkdown>
                              </div>
                            ) : (
                              <div className="text-sm whitespace-pre-wrap">{msg.content}</div>
                            )}
                          </div>
                        </div>
                      ))
                    )}
                    {isLoading && (
                      <div className="flex justify-start">
                        <div className="bg-muted rounded-lg p-3">
                          <ForwardedIconComponent name="Loader2" className="h-4 w-4 animate-spin" />
                        </div>
                      </div>
                    )}
                  </div>

                  {/* Chat Input */}
                  <div className="p-5 border-t-2 border-primary/20 bg-gradient-to-t from-background to-muted/20 shadow-inner">
                    <div className="flex gap-3 items-end">
                      <div className="flex-1 relative">
                        <textarea
                          value={chatMessage}
                          onChange={(e) => setChatMessage(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" && !e.shiftKey) {
                              e.preventDefault();
                              if (chatMessage.trim() && !isLoading) {
                                sendMessage();
                              }
                            }
                          }}
                          placeholder="Ask about the workflow, outputs, or errors..."
                          disabled={isLoading}
                          className="w-full min-h-[70px] max-h-[140px] resize-none rounded-lg border-2 border-input bg-background px-4 py-3 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:border-primary disabled:cursor-not-allowed disabled:opacity-50 transition-all shadow-sm"
                          rows={2}
                        />
                        <div className="absolute bottom-2 right-2 text-xs text-muted-foreground/70">
                          Enter to send • Shift+Enter for new line
                        </div>
                      </div>
                      <Button
                        onClick={sendMessage}
                        disabled={!chatMessage.trim() || isLoading}
                        size="default"
                        className="h-[70px] min-w-[70px] px-4 flex items-center justify-center transition-all hover:scale-105 disabled:hover:scale-100 shadow-md hover:shadow-lg disabled:shadow-sm"
                      >
                        <ForwardedIconComponent 
                          name="Send" 
                          className={`h-5 w-5 transition-transform ${isLoading ? "animate-pulse" : ""}`} 
                        />
                      </Button>
                    </div>
                    <div className="flex items-center gap-2 mt-3 text-xs text-muted-foreground">
                      <ForwardedIconComponent name="Info" className="h-3.5 w-3.5" />
                      <span>
                        {selectedOutputs.size === 0 && selectedErrors.size === 0
                          ? "Select outputs or errors from the sidebar for detailed analysis"
                          : `Ready to analyze ${selectedOutputs.size} output${selectedOutputs.size !== 1 ? 's' : ''} and ${selectedErrors.size} error${selectedErrors.size !== 1 ? 's' : ''}`}
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          ) : null}
        </div>
      </DialogContent>
    </Dialog>
  );
}
