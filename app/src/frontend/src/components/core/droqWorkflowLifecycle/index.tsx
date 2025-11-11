/**
 * Droq Workflow Lifecycle Management Component
 * 
 * Provides UI controls for managing Droq workflow lifecycle:
 * - Deploy workflow to Kubernetes
 * - Start/Stop deployed workflow
 * - View deployment status
 * - Monitor progress
 */

import { useState, useEffect } from "react";
import ForwardedIconComponent from "@/components/common/genericIconComponent";
import ShadTooltip from "@/components/common/shadTooltipComponent";
import { useDeployDroqWorkflowMutation } from "@/controllers/API/queries/droq/use-deploy-droq-workflow";
import { useStopDroqWorkflowMutation } from "@/controllers/API/queries/droq/use-stop-droq-workflow";
import { useStartDroqWorkflowMutation } from "@/controllers/API/queries/droq/use-start-droq-workflow";
import { useCleanDroqWorkflowMutation } from "@/controllers/API/queries/droq/use-clean-droq-workflow";
import { useGetDroqWorkflowStatusQuery } from "@/controllers/API/queries/droq/use-get-droq-workflow-status";
import { useGetDroqDeploymentByWorkflow } from "@/controllers/API/queries/droq/use-get-droq-deployment";
import useFlowStore from "@/stores/flowStore";
import { useShallow } from "zustand/react/shallow";
import useAlertStore from "@/stores/alertStore";
import { useDeploymentLogs } from "@/contexts/deploymentLogsContext";
import { useWorkflowLifecycleStore } from "@/stores/workflowLifecycleStore";
import StopWorkflowConfirmationModal from "@/modals/stopWorkflowConfirmationModal";
import CleanWorkflowConfirmationModal from "@/modals/cleanWorkflowConfirmationModal";
import BlockingOverlay from "@/components/core/blockingOverlay";
import { UseRequestProcessor } from "@/controllers/API/services/request-processor";

interface DroqWorkflowLifecycleProps {
  workflowName?: string;
  userId?: string;
  workflowType?: "droq" | "hybrid" | "langflow" | null;
}

export default function DroqWorkflowLifecycle({
  workflowName,
  userId,
  workflowType,
}: DroqWorkflowLifecycleProps): JSX.Element | null {
  const [isDeploying, setIsDeploying] = useState(false);
  const [deploymentStatus, setDeploymentStatus] = useState<string | null>(null);
  const [deploymentProgress, setDeploymentProgress] = useState<{
    progress: number;
    stage: string;
    errors?: Array<{ stage: string; message: string }>;
  } | null>(null);
  const { showStopModal, setShowStopModal, showCleanModal, setShowCleanModal, triggerDeployLogsDrawer } = useWorkflowLifecycleStore();
  // Manual tracking for clean pending state to ensure overlay shows
  const [isCleanPendingManual, setIsCleanPendingManual] = useState(false);
  
  const { setSuccessData, setErrorData } = useAlertStore();
  const currentFlow = useFlowStore((state) => state.currentFlow);
  const currentFlowId = currentFlow?.id || "";
  
  // Deployment logs context - get openModal function to trigger modal
  // The hook now returns a safe default if provider is not available
  const { openModal: openDeploymentModal } = useDeploymentLogs();
  
  // Detect workflow type if not provided
  const nodes = useFlowStore(useShallow((state) => state.nodes));
  const detectedType = workflowType || detectWorkflowType(nodes);

  // Check if editor is empty (no nodes)
  const isEditorEmpty = !nodes || nodes.length === 0;
  
  // ALWAYS show the component - let the backend handle validation
  // The component will show deploy button for any workflow
  // If workflowType is explicitly "langflow", we can hide it, but otherwise show it
  if (workflowType === "langflow") {
    return null;
  }
  
  // Use flow name from store if not provided
  const flowName = workflowName || currentFlow?.name || "";
  const flowUserId = userId || currentFlow?.user_id?.toString() || "";
  
  // Get queryClient for invalidating queries
  const { queryClient } = UseRequestProcessor();
  
  // Check if workflow is already deployed
  const { data: deploymentData, isLoading: isCheckingDeployment, refetch: refetchDeployment } =
    useGetDroqDeploymentByWorkflow(currentFlowId);
  
  // Determine if deployed - prioritize deploymentData over local state
  const isDeployed = deploymentData?.exists === true;
  
  // Get workflow status - ONLY if deployment exists (for logs/health info, NOT for status)
  // STATUS COMES FROM DATABASE ONLY
  const {
    data: statusData,
    refetch: refetchStatus,
    isFetching: isFetchingStatus,
    error: statusError,
  } = useGetDroqWorkflowStatusQuery(
    {
      workflow_name: flowName,
      user_id: flowUserId,
      limit: 10,
      since: "5m",
      workflow_id: currentFlowId, // Pass workflow_id to backend
    },
    {
      // ONLY enable if deployment exists AND we have flowName and flowUserId
      // This prevents querying status for workflows that have no deployment
      enabled: deploymentData?.exists === true && !!flowName && !!flowUserId && !!currentFlowId,
      refetchOnMount: true, // Always refetch on mount/refresh
      refetchOnWindowFocus: true, // Refetch when window regains focus
      refetchInterval: false, // DONT poll - database is the source of truth
      retry: false, // Don't retry if deployment doesn't exist
    },
  );
  
  // Deploy mutation
  const { mutate: deployWorkflow, isPending: isDeployPending } =
    useDeployDroqWorkflowMutation({
      onSuccess: (data) => {
        console.log("[DroqWorkflowLifecycle] Deployment successful", data);
        setIsDeploying(false);
        setDeploymentProgress(null);
        
        // Refetch deployment to get database status
        refetchDeployment();
        
        setSuccessData({
          title: "Deployment Successful",
          list: [
            `Deployment ID: ${data.deployment_id}`,
            `Status: ${data.status}`,
            `Namespace: ${data.workflow_status?.namespace || "N/A"}`,
          ],
          });
        
        // Refetch deployment after a delay to get updated status
        setTimeout(() => {
          refetchDeployment();
        }, 3000);
      },
      onError: (error: any) => {
        console.error("[DroqWorkflowLifecycle] Deployment failed:", error);
        setIsDeploying(false);
        setDeploymentProgress(null);
        setDeploymentStatus("error");
        
        // Extract error details from response
        const errorDetail = error?.response?.data?.detail || 
                           error?.response?.data?.message || 
                           error?.message || 
                           "Unknown error";
        
        const errorMessages = Array.isArray(errorDetail) 
          ? errorDetail 
          : [errorDetail];
        
        setErrorData({
          title: "Deployment Failed",
          list: errorMessages,
        });
        
        refetchDeployment();
      },
    });
  
  // Stop mutation
  const { mutate: stopWorkflow, isPending: isStopPending } =
    useStopDroqWorkflowMutation({
      onSuccess: (data) => {
        console.log("[DroqWorkflowLifecycle] Stop mutation onSuccess", data);
        // Refetch deployment to get updated database status
        refetchDeployment();
        setSuccessData({
          title: `Workflow Stopped: ${data.message}`,
          list: data.cleanup ? [
            `Namespace: ${data.cleanup.namespace?.status || "unknown"}`,
            `Artifacts: ${data.cleanup.artifacts?.status || "unknown"}`,
            `Logs: ${data.cleanup.logs?.status || "unknown"} (${data.cleanup.logs?.count || 0} deleted)`,
            `Database: ${data.cleanup.database?.status || "unknown"}`,
          ] : [],
        });
        // Refetch deployment multiple times to ensure we get the updated status
        setTimeout(() => {
          refetchDeployment();
        }, 500);
        setTimeout(() => {
          refetchDeployment();
        }, 2000);
      },
      onError: (error: any) => {
        // Refetch deployment to get current database status
        refetchDeployment();
        setErrorData({
          title: "Stop Failed",
          list: [error?.message || "Failed to stop workflow"],
        });
      },
    });
  
  // Start mutation
  const { mutate: startWorkflow, isPending: isStartPending } =
    useStartDroqWorkflowMutation({
      onSuccess: (data) => {
        // Refetch deployment data to get updated database status
        // Don't set status optimistically - let database be the source of truth
        refetchDeployment();
        setSuccessData({
          title: `Workflow Started: ${data.message}`,
        });
        // Refetch deployment again after a short delay to ensure we have the latest DB status
        setTimeout(() => {
          refetchDeployment();
        }, 1000);
      },
      onError: (error: any) => {
        // EDGE CASE: Handle 404 - namespace doesn't exist (workflow was cleaned up)
        // This is a valid edge case - deployment exists in DB but namespace was deleted
        if (error?.response?.status === 404) {
          console.warn("[DroqWorkflowLifecycle] Namespace not found (404) - workflow was likely cleaned up");
          setErrorData({
            title: "Cannot Start Workflow",
            list: [
              "Workflow namespace not found. The workflow may have been cleaned up.",
              "Please deploy the workflow again before starting.",
            ],
          });
          // Refetch deployment to update status
          refetchDeployment();
        } else {
        setErrorData({
          title: "Start Failed",
          list: [error?.message || "Failed to start workflow"],
        });
          // Refetch deployment to get current database status
          refetchDeployment();
        }
      },
    });
  
  // DATABASE STATUS IS THE ONLY SOURCE OF TRUTH
  // Initialize and update status ONLY from database
  useEffect(() => {
    // CRITICAL: Don't update status if we're explicitly stopping (preserve stopping state for overlay)
    if (deploymentStatus === "stopping" || isStopPending) {
      return;
    }
    
    if (deploymentData?.exists && deploymentData.deployment) {
      // Deployment exists - ALWAYS use status from database (registry)
      // Database is the ONLY source of truth - never use metadata or state service
      const dbStatus = deploymentData.deployment.status.toLowerCase();
      if (dbStatus) {
        if (deploymentStatus !== dbStatus) {
          console.log(`[DroqWorkflowLifecycle] Database status is ${dbStatus} - using ONLY database status`);
          setDeploymentStatus(dbStatus);
        }
      }
    } else if (deploymentData && !deploymentData.exists) {
      // Confirmed no deployment exists (only set if data is loaded, not if undefined)
      // CRITICAL: Set to null so deploy button shows
      setDeploymentStatus(null);
    }
    // Don't reset status if deploymentData is still loading (undefined)
  }, [deploymentData, deploymentStatus, isStopPending]);
  
  // NEVER update status from status query - database is the ONLY source of truth
  // The status query is only used for logs/health info, NOT for status
  
  // Handlers
  const handleDeploy = () => {
    if (!currentFlow || !flowName) {
      setErrorData({
        title: "Cannot Deploy",
        list: ["Workflow information is missing"],
      });
      return;
    }

    // Trigger deployment logs drawer to open
    triggerDeployLogsDrawer();

    setIsDeploying(true);
    setDeploymentProgress({ progress: 0, stage: "Starting deployment..." });
    setDeploymentStatus("deploying");

    // Let backend handle YAML conversion automatically
    // Just call deploy with flow_id - backend will convert if needed
    deployWorkflow({
      flow_id: currentFlowId,
      workflow_version: "1.0.0",
    });
  };
  
  const handleStop = () => {
    if (!flowName || !flowUserId) {
      setErrorData({
        title: "Cannot Stop",
        list: ["Workflow information is missing"],
      });
      return;
    }
    
    // Open confirmation modal
    setShowStopModal(true);
  };
  
  const handleConfirmStop = () => {
    if (!flowName || !flowUserId) return;
    
    console.log("[DroqWorkflowLifecycle] handleConfirmStop called", {
      flowName,
      flowUserId,
      currentStatus: deploymentStatus,
    });
    
    // Check if we can stop (only when RUNNING, not DEPLOYING)
    if (deploymentStatus === "deploying" || deploymentStatus === "building" || deploymentStatus === "validating") {
      setErrorData({
        title: "Cannot Stop Workflow",
        list: [
          `Workflow is currently ${deploymentStatus}. Please wait for deployment to complete before stopping.`,
        ],
      });
      setShowStopModal(false);
      return;
    }
    
    // Close modal
    setShowStopModal(false);
    
    // Set loading state immediately BEFORE calling the mutation
    // Force immediate state update - use multiple state updates to ensure React processes it
    console.log("[DroqWorkflowLifecycle] Setting deploymentStatus to 'stopping'");
    setDeploymentStatus("stopping");
    
    // Call mutation immediately - React Query will set isStopPending immediately
    // Default to cleanup=false (only stop pods, preserve logs and artifacts)
    console.log("[DroqWorkflowLifecycle] Calling stopWorkflow mutation (cleanup=false)");
    stopWorkflow({
      workflow_name: flowName,
      user_id: flowUserId,
      cleanup: false, // Only scale down pods, preserve logs and artifacts
    });
  };
  
  const handleStart = () => {
    if (!flowName || !flowUserId) {
      setErrorData({
        title: "Cannot Start",
        list: ["Workflow information is missing"],
      });
      return;
    }
    
    startWorkflow({
      workflow_name: flowName,
      user_id: flowUserId,
    });
  };
  
  // Clean mutation - removes deployment completely
  const { mutate: cleanWorkflow, isPending: isCleanPending } =
    useCleanDroqWorkflowMutation({
      onMutate: () => {
        console.log("[DroqWorkflowLifecycle] Clean mutation onMutate - showing overlay briefly");
        setIsCleanPendingManual(true);
        // Hide overlay after a brief moment to show the action started, but allow navigation
        // This gives visual feedback that cleanup started, but doesn't block navigation
        setTimeout(() => {
          console.log("[DroqWorkflowLifecycle] Hiding overlay to allow navigation (cleanup continues in background)");
          setIsCleanPendingManual(false);
        }, 1500); // Show overlay for 1.5 seconds, then hide to allow navigation
      },
      onSuccess: async (data) => {
        try {
          console.log("[DroqWorkflowLifecycle] Clean mutation onSuccess", data);
          
          // Build success message with safe property access
          const successList: string[] = [];
          if (data?.cleanup) {
            if (data.cleanup.namespace?.status) {
              successList.push(`Namespace: ${data.cleanup.namespace.status}`);
            }
            if (data.cleanup.artifacts?.status) {
              successList.push(`Artifacts: ${data.cleanup.artifacts.status}`);
            }
            if (data.cleanup.logs?.status) {
              const count = data.cleanup.logs.count ?? 0;
              successList.push(`Logs: ${data.cleanup.logs.status} (${count} deleted)`);
            }
            if (data.cleanup.database?.status) {
              successList.push(`Database: ${data.cleanup.database.status}`);
            }
          }
          
          setSuccessData({
            title: `Workflow Cleaned: ${data?.message || "Success"}`,
            list: successList.length > 0 ? successList : ["Deployment removed successfully"],
          });
          
          // Immediately invalidate queries to refresh workflows list and deployment status
          // This allows other workflows to show up immediately without blocking
          console.log("[DroqWorkflowLifecycle] Invalidating queries to refresh workflows list...");
          queryClient.invalidateQueries({ 
            queryKey: ["useGetDroqDeploymentByWorkflow"],
            refetchType: "active" // Only refetch active queries, don't block inactive ones
          });
          queryClient.invalidateQueries({ 
            queryKey: ["useGetRefreshFlowsQuery"],
            refetchType: "active"
          });
          queryClient.invalidateQueries({ 
            queryKey: ["useGetDroqDeployments"],
            refetchType: "active"
          });
          
          // HIDE OVERLAY IMMEDIATELY to allow navigation - don't wait for confirmation
          // The cleanup is done on the backend, and queries will refresh automatically
          console.log("[DroqWorkflowLifecycle] Hiding overlay immediately to allow navigation");
          setIsCleanPendingManual(false);
          
          // Background verification: check deployment status in the background (non-blocking)
          // This is just for logging/debugging, doesn't affect UI
          setTimeout(async () => {
            try {
              const result = await refetchDeployment();
              const deploymentExists = result.data?.exists === true;
              if (!deploymentExists) {
                console.log("[DroqWorkflowLifecycle] ✅ Deployment confirmed removed (background check)");
              } else {
                console.warn("[DroqWorkflowLifecycle] ⚠️ Deployment still exists (background check - UI not blocked)");
                // Do one more check after delay, but don't block UI
                setTimeout(async () => {
                  try {
                    const finalCheck = await refetchDeployment();
                    if (!finalCheck.data?.exists) {
                      console.log("[DroqWorkflowLifecycle] ✅ Deployment confirmed removed on second background check");
                    }
                  } catch (error) {
                    console.error("[DroqWorkflowLifecycle] Error in background check:", error);
                  }
                }, 2000);
              }
            } catch (error) {
              console.error("[DroqWorkflowLifecycle] Error in background deployment check:", error);
            }
          }, 1000); // Background check, doesn't affect UI
        } catch (error: any) {
          console.error("[DroqWorkflowLifecycle] Error in onSuccess handler:", error);
          setErrorData({
            title: "Error Processing Response",
            list: [error?.message || "An unexpected error occurred while processing the response"],
          });
          // Hide overlay after error
          setTimeout(() => {
            setIsCleanPendingManual(false);
          }, 1000);
        }
      },
      onError: (error: any) => {
        console.error("[DroqWorkflowLifecycle] Clean mutation error:", error);
        
        // Invalidate queries to refresh workflows list even on error
        queryClient.invalidateQueries({ 
          queryKey: ["useGetDroqDeploymentByWorkflow"],
          refetchType: "active"
        });
        queryClient.invalidateQueries({ 
          queryKey: ["useGetRefreshFlowsQuery"],
          refetchType: "active"
        });
        
        // Refetch deployment to get current database status
        refetchDeployment();
        
        // Wait a bit before hiding overlay on error to ensure user sees the error
        setTimeout(() => {
          setIsCleanPendingManual(false);
        }, 1000);
        
        // Extract error message from various possible error formats
        let errorMessage = "Failed to clean workflow";
        if (error?.response?.data?.detail) {
          errorMessage = error.response.data.detail;
        } else if (error?.response?.data?.message) {
          errorMessage = error.response.data.message;
        } else if (error?.message) {
          errorMessage = error.message;
        } else if (typeof error === "string") {
          errorMessage = error;
        }
        
        setErrorData({
          title: "Clean Failed",
          list: [errorMessage],
        });
      },
    });

  const handleConfirmClean = (e?: React.MouseEvent<HTMLButtonElement, MouseEvent>) => {
    try {
      if (e) {
        e.preventDefault();
        e.stopPropagation();
      }
      
      if (!flowName || !flowUserId) {
        setErrorData({
          title: "Cannot Clean",
          list: ["Workflow information is missing"],
        });
        setShowCleanModal(false);
        return;
      }
      
      console.log("[DroqWorkflowLifecycle] handleConfirmClean called", {
        flowName,
        flowUserId,
        isCleanPending,
        isCleanPendingManual,
      });
      
      // Set manual pending state IMMEDIATELY to show overlay
      console.log("[DroqWorkflowLifecycle] Setting isCleanPendingManual to true");
      setIsCleanPendingManual(true);
      
      // Close modal first
      setShowCleanModal(false);
      
      // Call clean endpoint - this should set isCleanPending to true
      console.log("[DroqWorkflowLifecycle] Calling cleanWorkflow mutation...");
      cleanWorkflow({
        workflow_name: flowName,
        user_id: flowUserId,
      });
      
      // Log after calling mutation to see if isCleanPending changes
      console.log("[DroqWorkflowLifecycle] cleanWorkflow mutation called, isCleanPending should be true now");
    } catch (error: any) {
      console.error("[DroqWorkflowLifecycle] Error in handleConfirmClean:", error);
      setErrorData({
        title: "Error",
        list: [error?.message || "An unexpected error occurred"],
      });
      setShowCleanModal(false);
    }
  };
  
  // Determine UI state - check both database deployment AND status service
  // During deployment, status service might have status even if deployment record doesn't exist yet
  const statusState = statusData?.workflow_status?.state?.toLowerCase();
  const isRunning = deploymentStatus === "running" || statusState === "running";
  const isStopped = deploymentStatus === "stopped" || statusState === "stopped";
  const isDeployingState = deploymentStatus === "deploying" || deploymentStatus === "building" || deploymentStatus === "validating" || 
                           statusState === "building" || statusState === "deploying" || statusState === "validating";
  const isStopping = deploymentStatus === "stopping" || statusState === "stopping";
  const isLoading = isDeployPending || isCheckingDeployment;
  
  // If we're deploying, consider it as "deployed" for UI purposes
  const isDeployedForUI = isDeployed || isDeployingState;
  
  // Blocking overlay - show during deploy, stop, start, and clean operations
  // Use manual pending state OR mutation pending state for clean operation
  const isCleanPendingFinal = isCleanPending || isCleanPendingManual;
  const shouldShowOverlay = isDeployPending || isStopPending || isStartPending || isStopping || isCleanPendingFinal;
  const overlayMessage = isDeployPending ? "Deploying Workflow" : isStopPending || isStopping ? "Stopping Workflow" : isStartPending ? "Starting Workflow" : "Cleaning Workflow";
  const overlaySubMessage = isDeployPending
    ? "Building artifacts and deploying to Kubernetes. This may take a few moments..."
    : isStopPending || isStopping
    ? "Scaling down pods. This may take a few moments..."
    : isStartPending
    ? "Scaling up pods. This may take a few moments..."
    : "Stopping pods, deleting namespace, removing artifacts, logs, and deployment record. Please wait until all cleanup is complete...";
  
  // Debug logging for overlay visibility - log whenever any pending state changes
  useEffect(() => {
    console.log("[DroqWorkflowLifecycle] Overlay state check", {
      isDeployPending,
      isStopPending,
      isStartPending,
      isStopping,
      isCleanPending,
      isCleanPendingManual,
      isCleanPendingFinal,
      shouldShowOverlay,
      overlayMessage,
    });
  }, [shouldShowOverlay, isDeployPending, isStopPending, isStartPending, isStopping, isCleanPending, isCleanPendingManual, isCleanPendingFinal, overlayMessage]);
  
  return (
    <>
      <BlockingOverlay
        isVisible={shouldShowOverlay}
        message={overlayMessage}
        subMessage={overlaySubMessage}
      />
      
      <div className="flex items-center gap-2">
        {!isDeployedForUI && !isDeployingState ? (
          // No deployment exists and not deploying - show Deploy button only
          <ShadTooltip content={isEditorEmpty ? "Cannot deploy: Editor is empty. Add some nodes first." : "Deploy workflow to Kubernetes"}>
            <button
              onClick={handleDeploy}
              disabled={isLoading || isDeploying || isEditorEmpty}
              className="flex items-center gap-1.5 rounded-md border bg-background px-2 py-1.5 text-sm transition-colors hover:bg-accent disabled:opacity-50 disabled:cursor-not-allowed"
              data-testid="droq-deploy-button"
            >
              <ForwardedIconComponent
                name={isDeploying ? "Loader2" : "Play"}
                className={`h-4 w-4 ${isDeploying ? "animate-spin" : ""}`}
              />
              <span className="hidden md:block">{isDeploying ? "Deploying..." : "Deploy"}</span>
            </button>
          </ShadTooltip>
        ) : (
          <>
            {/* Status display and buttons based on current state */}
            {isDeployingState && (
              <div className="flex items-center gap-1.5 text-sm text-muted-foreground">
                <ForwardedIconComponent name="Loader2" className="h-4 w-4 animate-spin" />
                <span className="hidden md:block">{deploymentStatus || statusState || "Deploying"}</span>
              </div>
            )}
            {isRunning && !isDeployingState && !isStopped && (
              <>
                <div className="flex items-center gap-1.5 text-sm text-muted-foreground">
                  <span className="hidden md:block">Running</span>
                </div>
                <ShadTooltip content={isStopping ? "Stopping workflow..." : "Stop workflow (pods only, preserves logs)"}>
          <button
                    onClick={handleStop}
                    disabled={isLoading || isStopping || isDeployingState}
            className="flex items-center gap-1.5 rounded-md border bg-background px-2 py-1.5 text-sm transition-colors hover:bg-accent disabled:opacity-50 disabled:cursor-not-allowed"
                    data-testid="droq-stop-button"
          >
            <ForwardedIconComponent
                      name={isStopping ? "Loader2" : "Square"}
                      className={`h-4 w-4 ${isStopping ? "animate-spin" : ""}`}
            />
                    <span className="hidden md:block">{isStopping ? "Stopping..." : "Stop"}</span>
          </button>
        </ShadTooltip>
              </>
            )}
          
            {isStopped && !isDeployingState && !isRunning && (
              <>
                <div className="flex items-center gap-1.5 text-sm text-muted-foreground">
                  <span className="hidden md:block">Stopped</span>
            </div>
                <ShadTooltip content={isStartPending ? "Starting workflow..." : "Start workflow"}>
              <button
                onClick={handleStart}
                    disabled={isLoading || isStartPending || isDeployingState}
                    className="flex items-center gap-1.5 rounded-md border bg-background px-2 py-1.5 text-sm transition-colors hover:bg-accent disabled:opacity-50 disabled:cursor-not-allowed"
                data-testid="droq-start-button"
              >
                <ForwardedIconComponent
                      name={isStartPending ? "Loader2" : "Play"}
                      className={`h-4 w-4 ${isStartPending ? "animate-spin" : ""}`}
                />
                    <span className="hidden md:block">{isStartPending ? "Starting..." : "Start"}</span>
              </button>
            </ShadTooltip>
              </>
            )}
          
            {/* Clean button - always visible when deployment exists (icon only) */}
            {/* Allow cleaning even when stuck in deploying state - this is the way to recover from stuck deployments */}
            <ShadTooltip content="Remove deployment completely (deletes namespace, artifacts, logs, and deployment record)">
              <button
                onClick={() => {
                  setShowCleanModal(true);
                }}
                disabled={isLoading || isCleanPending}
                className="flex items-center gap-1.5 rounded-md border bg-background px-2 py-1.5 text-sm transition-colors hover:bg-accent hover:text-destructive disabled:opacity-50 disabled:cursor-not-allowed"
                data-testid="droq-clean-button"
              >
                <ForwardedIconComponent
                  name={isCleanPending ? "Loader2" : "Trash2"}
                  className={`h-4 w-4 ${isCleanPending ? "animate-spin" : ""}`}
                />
              </button>
            </ShadTooltip>
            <CleanWorkflowConfirmationModal
              open={showCleanModal}
              setOpen={setShowCleanModal}
              onConfirm={handleConfirmClean}
              workflowName={flowName}
            />
          </>
        )}
            </div>
            
      <StopWorkflowConfirmationModal
        open={showStopModal}
        setOpen={setShowStopModal}
        onConfirm={handleConfirmStop}
        workflowName={flowName}
      />
    </>
  );
}

// Helper function to detect workflow type
function detectWorkflowType(nodes: any[]): "droq" | "hybrid" | "langflow" | null {
  if (!nodes || nodes.length === 0) {
    return null;
  }
  
  // Check if any node has Droq-specific properties
  const hasDroqNodes = nodes.some((node: any) => {
    const nodeType = node.data?.type || node.type;
    return nodeType && (
      nodeType.includes("droq") ||
      nodeType.includes("stream") ||
      nodeType.includes("compute")
    );
  });
  
  if (hasDroqNodes) {
    // Check if it's pure Droq or hybrid
    const hasLangflowNodes = nodes.some((node: any) => {
      const nodeType = node.data?.type || node.type;
      return nodeType && !nodeType.includes("droq") && !nodeType.includes("stream") && !nodeType.includes("compute");
    });
    
    return hasLangflowNodes ? "hybrid" : "droq";
  }
  
  return "langflow";
}
