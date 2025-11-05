import { useState, useEffect, useMemo } from "react";
import IconComponent from "@/components/common/genericIconComponent";
import { useGetDroqDeploymentByWorkflow } from "@/controllers/API/queries/droq/use-get-droq-deployment";
import { useGetDroqWorkflowStatusQuery } from "@/controllers/API/queries/droq/use-get-droq-workflow-status";
import { useGetDroqDeploymentLogs } from "@/controllers/API/queries/droq/use-get-droq-deployment-logs";
import { useGetDroqWorkflowLogs } from "@/controllers/API/queries/droq/use-get-droq-workflow-logs";
import useFlowsManagerStore from "@/stores/flowsManagerStore";
import useAuthStore from "@/stores/authStore";
import BaseModal from "../baseModal";
import { Button } from "@/components/ui/button";

interface DeploymentLogsModalProps {
  children: React.ReactNode;
  autoOpen?: boolean;
  onOpenChange?: (open: boolean) => void;
}

export default function DeploymentLogsModal({
  children,
  autoOpen = false,
  onOpenChange,
}: DeploymentLogsModalProps): JSX.Element {
  const currentFlowId = useFlowsManagerStore((state) => state.currentFlowId);
  const currentFlow = useFlowsManagerStore((state) => state.currentFlow);
  const userData = useAuthStore((state) => state.userData);
  const [open, setOpen] = useState(autoOpen);
  
  // Auto-open when autoOpen prop changes to true
  useEffect(() => {
    if (autoOpen) {
      setOpen(true);
    } else if (!autoOpen && open) {
      // Don't auto-close, only auto-open
      // setOpen(false);
    }
  }, [autoOpen]);

  // Notify parent of open state changes
  useEffect(() => {
    if (onOpenChange) {
      onOpenChange(open);
    }
  }, [open, onOpenChange]);

  // Get deployment data
  const { data: deploymentData, isLoading: isLoadingDeployment } = 
    useGetDroqDeploymentByWorkflow(currentFlowId);
  
  // Use workflow name from deployment OR current flow (for in-progress deployments)
  // This allows showing logs during deployment before DB registration
  const workflowName = deploymentData?.deployment?.workflow_name || currentFlow?.name || "";
  const userId = userData?.id || "";
  
  // Query status if:
  // 1. Deployment exists in DB, OR
  // 2. Modal is open and we have flow name/user (for in-progress deployments)
  // This allows showing logs during deployment even before DB registration
  const hasValidDeployment = deploymentData?.exists === true && !!workflowName && !!userId;
  const canQueryStatus = open && !!workflowName && !!userId && !!currentFlowId;
  
  // Get workflow status with logs - enable during deployment (before DB registration)
  const {
    data: statusData,
    isLoading: isLoadingStatus,
    isFetching: isFetchingStatus,
  } = useGetDroqWorkflowStatusQuery(
    {
      workflow_name: workflowName,
      user_id: userId,
      workflow_id: currentFlowId, // Pass workflow_id to get status from state service
      limit: 50,
      since: "5m",
    },
    {
      enabled: canQueryStatus, // Enable during deployment (even if not in DB yet)
      refetchInterval: open && canQueryStatus ? 3000 : false, // Poll every 3s when open (faster during deployment)
    }
  );

  // Extract workflow_status from multiple sources (priority order):
  // 1. Status query (from state service - most up-to-date, works during deployment)
  // 2. Deployment metadata (from database - after registration)
  const workflowStatus = useMemo(() => {
    // PRIORITY 1: Status from state service (works during deployment, before DB registration)
    if (statusData?.workflow_status) {
      return statusData.workflow_status;
    }
    
    // PRIORITY 2: Status from deployment metadata (after DB registration)
    const meta = deploymentData?.deployment?.metadata || deploymentData?.deployment?.deployment_metadata;
    if (meta?.workflow_status) {
      return meta.workflow_status;
    }
    
    return null;
  }, [deploymentData, statusData]);

  // Get deployment logs from database (if deployment exists)
  const deploymentId = deploymentData?.deployment?.id || null;
  const {
    data: deploymentLogs,
    isLoading: isLoadingDeploymentLogs,
    isFetching: isFetchingDeploymentLogs,
  } = useGetDroqDeploymentLogs(
    {
      deployment_id: deploymentId,
      since: "1h",
      limit: 200,
    },
    {
      enabled: open && !!deploymentId,
      refetchInterval: open && !!deploymentId ? 3000 : false, // Poll every 3s when open
    }
  );

  // Also try workflow logs as fallback (if deployment_id not available yet)
  const {
    data: workflowLogs,
    isLoading: isLoadingWorkflowLogs,
    isFetching: isFetchingWorkflowLogs,
  } = useGetDroqWorkflowLogs(
    {
      workflow_id: currentFlowId,
      since: "1h",
      limit: 200,
    },
    {
      enabled: open && !!currentFlowId && !deploymentId, // Only if no deployment_id yet
      refetchInterval: open && !!currentFlowId && !deploymentId ? 3000 : false,
    }
  );

  // Use deployment logs if available, otherwise workflow logs
  const logs = deploymentLogs || workflowLogs || [];

  const isLoading = isLoadingDeployment || (isLoadingStatus && canQueryStatus) || isLoadingDeploymentLogs || isLoadingWorkflowLogs;
  
  // Show data if:
  // 1. Deployment exists in DB, OR
  // 2. We have workflow_status from state service (during deployment)
  // 3. We have logs from database
  const hasData = deploymentData?.exists === true || workflowStatus !== null || logs.length > 0;

  return (
    <BaseModal
      open={open}
      setOpen={setOpen}
      size="x-large"
    >
      <BaseModal.Trigger asChild>{children}</BaseModal.Trigger>
      <BaseModal.Header description="View deployment build logs and progress.">
        <div className="flex w-full justify-between items-center">
          <div className="flex items-center gap-2">
            <IconComponent name="Terminal" className="h-5 w-5" />
            <span>Deployment Logs</span>
            {(isFetchingStatus || isLoading) && (
              <IconComponent name="Loader2" className="h-4 w-4 animate-spin" />
            )}
          </div>
        </div>
      </BaseModal.Header>
      <BaseModal.Content>
        <div className="flex flex-col h-full max-h-[70vh]">
        {/* Loading State - Only show if truly no data and still loading */}
        {isLoading && !hasData && !workflowStatus && (
          <div className="flex flex-col items-center justify-center h-full min-h-[400px] text-muted-foreground">
            <IconComponent name="Loader2" className="h-8 w-8 animate-spin mb-4" />
            <p className="text-sm">Waiting for deployment logs...</p>
            <p className="text-xs mt-2 opacity-75">Deployment in progress</p>
          </div>
        )}

        {/* Content - Show if we have workflow_status OR deployment data */}
        {(hasData || workflowStatus) && (
          <div className="flex-1 overflow-auto px-4 py-3 space-y-4">
            {/* Show deployment build logs from database */}
            {logs.length > 0 && (
              <div className="space-y-2">
                <div className="flex items-center gap-2 text-sm font-semibold border-b pb-2">
                  <IconComponent name="Activity" className="h-4 w-4 text-blue-500" />
                  <span>Deployment Build Logs</span>
                  {(isFetchingDeploymentLogs || isFetchingWorkflowLogs) && (
                    <IconComponent name="Loader2" className="h-3 w-3 animate-spin" />
                  )}
                </div>
                <div className="ml-4 space-y-1 max-h-[400px] overflow-y-auto">
                  {logs.map((log: any) => (
                    <div
                      key={log.id}
                      className={`bg-secondary/50 rounded-md p-2 font-mono text-xs border-l-2 ${
                        log.log_level === "ERROR"
                          ? "border-l-destructive"
                          : log.log_level === "WARNING"
                          ? "border-l-yellow-500"
                          : "border-l-blue-500"
                      }`}
                    >
                      <div className="flex items-center gap-2 mb-1">
                        <span className={`text-xs font-semibold ${
                          log.log_level === "ERROR"
                            ? "text-destructive"
                            : log.log_level === "WARNING"
                            ? "text-yellow-600 dark:text-yellow-500"
                            : "text-blue-600 dark:text-blue-500"
                        }`}>
                          [{log.log_level}]
                        </span>
                        <span className="text-xs text-muted-foreground">{log.stage}</span>
                        <span className="text-xs text-muted-foreground ml-auto">
                          {new Date(log.timestamp).toLocaleTimeString()}
                        </span>
                      </div>
                      <div className="text-xs">{log.message}</div>
                      {log.details && Object.keys(log.details).length > 0 && (
                        <div className="mt-1 text-xs opacity-75 font-mono bg-black/10 p-1 rounded">
                          <pre className="whitespace-pre-wrap">
                            {JSON.stringify(log.details, null, 2)}
                          </pre>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Show deployment logs/stages during active deployment (from state service) */}
            {workflowStatus && (workflowStatus.state === "DEPLOYING" || workflowStatus.state === "BUILDING" || workflowStatus.state === "VALIDATING") && (
              <div className="space-y-2">
                <div className="flex items-center gap-2 text-sm font-semibold border-b pb-2">
                  <IconComponent name="Activity" className="h-4 w-4 text-blue-500" />
                  <span>Current Status</span>
                </div>
                <div className="ml-4 space-y-2">
                  <div className="bg-secondary/50 rounded-md p-3 font-mono text-xs">
                    <div className="flex items-center gap-2 mb-2">
                      <IconComponent name="Loader2" className="h-3 w-3 animate-spin" />
                      <span className="font-semibold">{workflowStatus.current_stage || "Initializing..."}</span>
                    </div>
                    {workflowStatus.progress !== undefined && (
                      <div className="text-muted-foreground text-xs">
                        Progress: {Math.round(workflowStatus.progress * 100)}%
                      </div>
                    )}
                    {workflowStatus.state === "VALIDATING" && (
                      <div className="text-xs text-muted-foreground mt-2">
                        Validating YAML configuration...
                      </div>
                    )}
                    {workflowStatus.state === "BUILDING" && (
                      <div className="text-xs text-muted-foreground mt-2">
                        Building artifacts and generating Kubernetes manifests...
                      </div>
                    )}
                    {workflowStatus.state === "DEPLOYING" && (
                      <div className="text-xs text-muted-foreground mt-2">
                        Deploying to Kubernetes cluster...
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )}
            {/* Deployment Status */}
            {workflowStatus ? (
              <div className="space-y-3">
                <div className="flex items-center gap-2 text-sm font-semibold border-b pb-2">
                  <IconComponent name="Info" className="h-4 w-4 text-blue-500" />
                  <span>Deployment Status</span>
                </div>
                <div className="ml-4 space-y-1">
                  <div className="text-muted-foreground">
                    <span className="font-semibold">State:</span> {workflowStatus.state || "Unknown"}
                  </div>
                  {workflowStatus.current_stage && (
                    <div className="text-muted-foreground">
                      <span className="font-semibold">Stage:</span> {workflowStatus.current_stage}
                    </div>
                  )}
                  {workflowStatus.progress !== undefined && (
                    <div className="text-muted-foreground">
                      <span className="font-semibold">Progress:</span> {Math.round(workflowStatus.progress * 100)}%
                      <div className="w-full h-2 bg-secondary rounded-full mt-1 overflow-hidden">
                        <div
                          className="h-full bg-primary transition-all duration-300"
                          style={{ width: `${workflowStatus.progress * 100}%` }}
                        />
                      </div>
                    </div>
                  )}
                  {workflowStatus.namespace && (
                    <div className="text-muted-foreground">
                      <span className="font-semibold">Namespace:</span> {workflowStatus.namespace}
                    </div>
                  )}
                </div>
              </div>
            ) : deploymentData?.deployment ? (
              // Show basic deployment info if workflow_status not available yet
              <div className="space-y-3">
                <div className="flex items-center gap-2 text-sm font-semibold border-b pb-2">
                  <IconComponent name="Info" className="h-4 w-4 text-blue-500" />
                  <span>Deployment Status</span>
                </div>
                <div className="ml-4 space-y-1">
                  <div className="text-muted-foreground">
                    <span className="font-semibold">Status:</span> {deploymentData.deployment.status}
                  </div>
                  <div className="text-muted-foreground">
                    <span className="font-semibold">Namespace:</span> {deploymentData.deployment.namespace}
                  </div>
                  <div className="text-muted-foreground">
                    <span className="font-semibold">Workflow:</span> {deploymentData.deployment.workflow_name}
                  </div>
                  {isLoadingStatus && (
                    <div className="text-xs text-muted-foreground flex items-center gap-2">
                      <IconComponent name="Loader2" className="h-3 w-3 animate-spin" />
                      <span>Loading detailed status...</span>
                    </div>
                  )}
                </div>
              </div>
            ) : null}

            {/* Errors */}
            {workflowStatus?.errors && workflowStatus.errors.length > 0 && (
              <div className="space-y-2">
                <div className="flex items-center gap-2 text-sm font-semibold text-destructive border-b border-destructive/20 pb-2">
                  <IconComponent name="AlertCircle" className="h-4 w-4" />
                  <span>Errors</span>
                </div>
                <div className="ml-4 space-y-2">
                  {workflowStatus.errors.map((error: any, idx: number) => (
                    <div key={idx} className="text-destructive/80 bg-destructive/10 p-3 rounded border border-destructive/20">
                      <div className="font-semibold text-sm mb-1">
                        [{error.stage}] {error.error_type || "Error"}
                      </div>
                      <div className="text-xs">{error.message}</div>
                      {error.details && Object.keys(error.details).length > 0 && (
                        <div className="mt-2 text-xs opacity-75 font-mono bg-black/10 p-2 rounded">
                          <pre className="whitespace-pre-wrap">
                            {JSON.stringify(error.details, null, 2)}
                          </pre>
                        </div>
                      )}
                      {error.timestamp && (
                        <div className="mt-1 text-xs opacity-50">
                          {new Date(error.timestamp).toLocaleString()}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Warnings */}
            {workflowStatus?.warnings && workflowStatus.warnings.length > 0 && (
              <div className="space-y-2">
                <div className="flex items-center gap-2 text-sm font-semibold text-yellow-600 dark:text-yellow-500 border-b border-yellow-500/20 pb-2">
                  <IconComponent name="AlertTriangle" className="h-4 w-4" />
                  <span>Warnings</span>
                </div>
                <div className="ml-4 space-y-2">
                  {workflowStatus.warnings.map((warning: string, idx: number) => (
                    <div key={idx} className="text-yellow-600 dark:text-yellow-500 bg-yellow-500/10 p-3 rounded border border-yellow-500/20">
                      {warning}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Deployment Information */}
            {workflowStatus?.deployment_info && (
              <div className="space-y-2">
                <div className="flex items-center gap-2 text-sm font-semibold border-b pb-2">
                  <IconComponent name="Server" className="h-4 w-4 text-green-500" />
                  <span>Deployment Information</span>
                </div>
                <div className="ml-4 text-muted-foreground font-mono text-xs">
                  <pre className="whitespace-pre-wrap bg-secondary/50 p-3 rounded">
                    {JSON.stringify(workflowStatus.deployment_info, null, 2)}
                  </pre>
                </div>
              </div>
            )}

            {/* Build Artifacts Path */}
            {(workflowStatus?.build_artifacts_path || 
              (deploymentData?.deployment?.metadata || deploymentData?.deployment?.deployment_metadata)?.artifact_path) && (
              <div className="space-y-2">
                <div className="flex items-center gap-2 text-sm font-semibold border-b pb-2">
                  <IconComponent name="Folder" className="h-4 w-4" />
                  <span>Build Artifacts</span>
                </div>
                <div className="ml-4 text-muted-foreground font-mono text-xs break-all bg-secondary/50 p-3 rounded">
                  {workflowStatus?.build_artifacts_path || 
                   (deploymentData?.deployment?.metadata || deploymentData?.deployment?.deployment_metadata)?.artifact_path}
                </div>
              </div>
            )}

            {/* Deployment Metadata Summary */}
            {deploymentData?.deployment && (
              <div className="space-y-2">
                <div className="flex items-center gap-2 text-sm font-semibold border-b pb-2">
                  <IconComponent name="Database" className="h-4 w-4" />
                  <span>Deployment Record</span>
                </div>
                <div className="ml-4 space-y-1 text-muted-foreground text-xs">
                  <div><span className="font-semibold">ID:</span> {deploymentData.deployment.id}</div>
                  <div><span className="font-semibold">Status:</span> {deploymentData.deployment.status}</div>
                  <div><span className="font-semibold">Namespace:</span> {deploymentData.deployment.namespace}</div>
                  {deploymentData.deployment.created_at && (
                    <div><span className="font-semibold">Created:</span> {new Date(deploymentData.deployment.created_at).toLocaleString()}</div>
                  )}
                  {deploymentData.deployment.updated_at && (
                    <div><span className="font-semibold">Updated:</span> {new Date(deploymentData.deployment.updated_at).toLocaleString()}</div>
                  )}
                </div>
              </div>
            )}

            {/* Empty State - No deployment and no status */}
            {!isLoading && !deploymentData?.exists && !workflowStatus && (
              <div className="flex flex-col items-center justify-center h-full min-h-[200px] text-muted-foreground">
                <IconComponent name="FileText" className="h-8 w-8 mb-2 opacity-50" />
                <p className="text-sm">No deployment found</p>
                <p className="text-xs mt-1 opacity-75">Deploy the workflow to see deployment logs</p>
              </div>
            )}
          </div>
        )}
        </div>
      </BaseModal.Content>
    </BaseModal>
  );
}

