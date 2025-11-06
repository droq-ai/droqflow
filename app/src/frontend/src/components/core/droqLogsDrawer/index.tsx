import { useState, useEffect, useMemo } from "react";
import { Panel } from "@xyflow/react";
import ForwardedIconComponent from "@/components/common/genericIconComponent";
import { Button } from "@/components/ui/button";
import DeploymentLogsModal from "@/modals/deploymentLogsModal";
import FlowLogsModal from "@/modals/flowLogsModal";
import { useGetDroqDeploymentByWorkflow } from "@/controllers/API/queries/droq/use-get-droq-deployment";
import { useGetDroqWorkflowStatusQuery } from "@/controllers/API/queries/droq/use-get-droq-workflow-status";
import useFlowsManagerStore from "@/stores/flowsManagerStore";
import useAuthStore from "@/stores/authStore";
import { useDeploymentLogs } from "@/contexts/deploymentLogsContext";
import { useGetDroqDeploymentLogs } from "@/controllers/API/queries/droq/use-get-droq-deployment-logs";
import { useGetDroqWorkflowLogs } from "@/controllers/API/queries/droq/use-get-droq-workflow-logs";
import { useGetDroqRuntimeLogs } from "@/controllers/API/queries/droq/use-get-droq-runtime-logs";
import { useSidebar } from "@/components/ui/sidebar";

type DrawerType = "deployment" | "runtime" | null;

const disabledClassName = "flex items-center justify-start !gap-1.5 text-left cursor-not-allowed opacity-50 text-muted-foreground bg-background hover:bg-slate-400";
const enabledClassName = "flex items-center justify-start !gap-1.5 text-left";
const DrawerTabs: React.FC<{ openDrawer: DrawerType; setOpenDrawer: (drawer: DrawerType) => void}> = (
  {
    openDrawer,
    setOpenDrawer,
  }
) => {
  const disableDeplymentButton = useMemo(() => {
    return Boolean(openDrawer === "deployment");
  }, [openDrawer]);

  const disableRuntimeButton = useMemo(() => {
    return Boolean(openDrawer === "runtime");
  }, [openDrawer]);
  

  const openDrawerHandler = (drawer: DrawerType) => {
    if(openDrawer !== drawer){
      setOpenDrawer(drawer);
    }
  }

  return (
      <div className='flex flex-row gap-2 mr-6'>
          <Button
              variant='primary'
              size='sm'
              className={
                  disableDeplymentButton ? disabledClassName : enabledClassName
              }
              onClick={() => openDrawerHandler("deployment")}
              disabled={disableDeplymentButton}
          >
              <ForwardedIconComponent
                  name='Terminal'
                  className='text-primary'
              />
              <span className='text-mmd font-normal'>Deployment</span>
          </Button>
          <Button
              disabled={disableRuntimeButton}
              variant='primary'
              size='sm'
              className={
                  disableRuntimeButton ? disabledClassName : enabledClassName
              }
              onClick={() => openDrawerHandler("runtime")}
          >
              <ForwardedIconComponent
                  name='Terminal'
                  className='text-primary'
              />
              <span className='text-mmd font-normal'>Runtime</span>
          </Button>
      </div>
  );
}

export default function DroqLogsDrawer() {
  const currentFlowId = useFlowsManagerStore((state) => state.currentFlowId);
  const currentFlow = useFlowsManagerStore((state) => state.currentFlow);
  const userData = useAuthStore((state) => state.userData);
  const [openDrawer, setOpenDrawer] = useState<DrawerType>(null);
  const { shouldOpen, closeModal } = useDeploymentLogs();
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [modalType, setModalType] = useState<DrawerType>(null);
  const { open: sidebarOpen, state: sidebarState } = useSidebar();
  const [previousDrawer, setPreviousDrawer] = useState<DrawerType>(null);
  const [shouldAnimate, setShouldAnimate] = useState(false);

  useEffect(() => {
    if ((previousDrawer === null && openDrawer !== null) || (previousDrawer !== null && openDrawer === null)) {
      setShouldAnimate(true);
    } else {
      setShouldAnimate(false);
    }
    setPreviousDrawer(openDrawer);
  }, [openDrawer, previousDrawer]);

  const { data: deploymentData } = useGetDroqDeploymentByWorkflow(currentFlowId);

  // Check workflow status to see if deployment is in progress
  const workflowName = deploymentData?.deployment?.workflow_name || currentFlow?.name || "";
  const userId = userData?.id || "";
  
  const { data: statusData } = useGetDroqWorkflowStatusQuery(
    {
      workflow_name: workflowName,
      user_id: userId,
      workflow_id: currentFlowId,
      limit: 10,
      since: "5m",
    },
    {
      enabled: !!workflowName && !!userId && !!currentFlowId,
      refetchInterval: openDrawer ? 3000 : false,
    }
  );

  // Auto-open drawer when shouldOpen changes to true
  useEffect(() => {
    if (shouldOpen) {
      setOpenDrawer("deployment");
      closeModal();
    }
  }, [shouldOpen, closeModal]);

  // ALWAYS show buttons - let users access logs even if deployment doesn't exist yet
  // Always show both buttons for better UX (users can access logs anytime)
  const workflowStatus = statusData?.workflow_status;
  const showDeploymentButton = true; // Always show deployment logs button
  const showRuntimeButton = true; // Always show runtime logs button

  // Get runtime logs for runtime drawer (from running pods/agents)
  const shouldFetchRuntimeLogs = openDrawer === "runtime" && !!workflowName && !!userId && !!currentFlowId;
  const {
    data: runtimeLogsData,
    isLoading: isLoadingRuntimeLogs,
    isFetching: isFetchingRuntimeLogs,
    error: runtimeLogsError,
  } = useGetDroqRuntimeLogs(
    {
      workflow_name: workflowName,
      user_id: userId,
      limit: 50,
      since: "30m",
    },
    {
      enabled: shouldFetchRuntimeLogs,
      refetchInterval: shouldFetchRuntimeLogs ? 5000 : false, // Poll every 5s when open
    }
  );
  
  // Debug logging
  useEffect(() => {
    if (openDrawer === "runtime") {
      console.log("[DroqLogsDrawer] Runtime logs debug:", {
        workflowName,
        userId,
        shouldFetchRuntimeLogs,
        runtimeLogsData,
        isLoadingRuntimeLogs,
        isFetchingRuntimeLogs,
        runtimeLogsError,
        logsCount: runtimeLogsData?.logs ? Object.keys(runtimeLogsData.logs).length : 0,
      });
    }
  }, [openDrawer, workflowName, userId, shouldFetchRuntimeLogs, runtimeLogsData, isLoadingRuntimeLogs, isFetchingRuntimeLogs, runtimeLogsError]);

  // Get logs for deployment drawer
  const deploymentId = deploymentData?.deployment?.id || null;
  const shouldFetchDeploymentLogs = openDrawer === "deployment" && !!deploymentId && !!currentFlowId;
  // Always try workflow logs if drawer is open, even if deploymentId exists (workflow logs show all deployments)
  const shouldFetchWorkflowLogs = openDrawer === "deployment" && !!currentFlowId;
  
  const { data: deploymentLogs, isLoading: isLoadingDeploymentLogs, error: deploymentLogsError, isFetching: isFetchingDeploymentLogs } = useGetDroqDeploymentLogs(
    {
      deployment_id: deploymentId,
      // No 'since' parameter - get all logs for this deployment regardless of time
      limit: 500, // Increased limit to get more logs
    },
    {
      enabled: shouldFetchDeploymentLogs,
      refetchInterval: shouldFetchDeploymentLogs ? 3000 : false,
    }
  );

  // Also try workflow logs (for in-progress deployments without deploymentId yet, or as fallback)
  const { data: workflowLogs, isLoading: isLoadingWorkflowLogs, error: workflowLogsError, isFetching: isFetchingWorkflowLogs } = useGetDroqWorkflowLogs(
    {
      workflow_id: currentFlowId,
      limit: 500,
    },
    {
      enabled: shouldFetchWorkflowLogs,
      refetchInterval: shouldFetchWorkflowLogs ? 3000 : false,
    }
  );

  // Combine logs: prefer deployment logs, but also include workflow logs if they exist
  const logs = useMemo(() => {
    // If we have deployment logs with content, use them
    if (deploymentLogs && Array.isArray(deploymentLogs) && deploymentLogs.length > 0) {
      return deploymentLogs;
    }
    // If we have workflow logs with content, use them
    if (workflowLogs && Array.isArray(workflowLogs) && workflowLogs.length > 0) {
      return workflowLogs;
    }
    // If deploymentLogs is an empty array (loaded but empty), return it
    if (deploymentLogs && Array.isArray(deploymentLogs)) {
      return deploymentLogs;
    }
    // If workflowLogs is an empty array (loaded but empty), return it
    if (workflowLogs && Array.isArray(workflowLogs)) {
      return workflowLogs;
    }
    return [];
  }, [deploymentLogs, workflowLogs]);
  
  // Only show loading if we don't have any data yet
  const isLoadingLogs = (isLoadingDeploymentLogs && deploymentLogs === undefined) || (isLoadingWorkflowLogs && workflowLogs === undefined);
  
  // Debug logging
  useEffect(() => {
    if (openDrawer === "deployment") {
      console.log("[DroqLogsDrawer] Debug:", {
        deploymentId,
        currentFlowId,
        shouldFetchDeploymentLogs,
        shouldFetchWorkflowLogs,
        deploymentLogs: deploymentLogs,
        workflowLogs: workflowLogs,
        deploymentLogsCount: deploymentLogs?.length ?? "undefined",
        workflowLogsCount: workflowLogs?.length ?? "undefined",
        deploymentLogsIsUndefined: deploymentLogs === undefined,
        workflowLogsIsUndefined: workflowLogs === undefined,
        logs: logs,
        logsCount: logs.length,
        isLoadingLogs,
        isLoadingDeploymentLogs,
        isLoadingWorkflowLogs,
        isFetchingDeploymentLogs,
        isFetchingWorkflowLogs,
        deploymentLogsError,
        workflowLogsError,
      });
    }
  }, [openDrawer, deploymentId, currentFlowId, deploymentLogs, workflowLogs, logs, isLoadingLogs, isLoadingDeploymentLogs, isLoadingWorkflowLogs, isFetchingDeploymentLogs, isFetchingWorkflowLogs, deploymentLogsError, workflowLogsError]);

  const handleExpand = (type: DrawerType) => {
    setModalType(type);
    setIsModalOpen(true);
  };

  const handleCloseModal = () => {
    setIsModalOpen(false);
    setModalType(null);
  };

  // Always show the component - never hide it

  return (
    <>
      {/* Bottom Left Buttons */}
      <Panel
        data-testid="droq_logs_drawer_buttons"
        className="react-flow__controls !m-2 rounded-md"
        position="bottom-left"
      >
        <div className="flex flex-row gap-2">
          {showDeploymentButton && (
            <Button
              variant="primary"
              size="sm"
              className="flex items-center justify-start !gap-1.5 text-left"
              onClick={() => setOpenDrawer(openDrawer === "deployment" ? null : "deployment")}
            >
              <ForwardedIconComponent name="Terminal" className="text-primary" />
              <span className="text-mmd font-normal">Deployment</span>
            </Button>
          )}
          {showRuntimeButton && (
            <Button
              variant="primary"
              size="sm"
              className="flex items-center justify-start !gap-1.5 text-left"
              onClick={() => setOpenDrawer(openDrawer === "runtime" ? null : "runtime")}
            >
              <ForwardedIconComponent name="Terminal" className="text-primary" />
              <span className="text-mmd font-normal">Runtime</span>
            </Button>
          )}
        </div>
      </Panel>

      {/* Deployment Drawer */}
      {openDrawer === "deployment" && (
        <div
          className={`fixed bottom-0 right-0 z-[100] bg-background border-t border-border shadow-lg ${
            shouldAnimate ? "animate-in slide-in-from-bottom duration-300" : ""
          } ${
            sidebarOpen && sidebarState === "expanded" ? "left-[17.5rem]" : "left-0"
          }`}
          style={{
            transition: "left 0.2s ease-linear",
          }}
        >
          <div className="flex flex-col h-[50vh] max-h-[600px]">
            {/* Header */}
            <div className="flex items-center justify-between px-4 py-3 border-b border-border bg-muted/50">
              <div className="flex items-center gap-2">
                {/* <ForwardedIconComponent name="Terminal" className="h-4 w-4" />
                <h3 className="font-semibold text-sm">Deployment Logs</h3> */}
                <DrawerTabs
                  openDrawer={openDrawer}
                  setOpenDrawer={setOpenDrawer}
                />
                {(workflowStatus?.state === "BUILDING" || workflowStatus?.state === "DEPLOYING") && (
                  <ForwardedIconComponent name="Loader2" className="h-3 w-3 animate-spin text-primary" />
                )}
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => handleExpand("deployment")}
                  className="flex items-center justify-center w-6 h-6 rounded-md hover:bg-accent transition-colors"
                  aria-label="Expand deployment logs"
                >
                  <ForwardedIconComponent name="Maximize2" className="h-4 w-4" />
                </button>
                <button
                  onClick={() => setOpenDrawer(null)}
                  className="flex items-center justify-center w-6 h-6 rounded-md hover:bg-accent transition-colors"
                  aria-label="Close deployment logs"
                >
                  <ForwardedIconComponent name="X" className="h-4 w-4" />
                </button>
              </div>
            </div>

            {/* Logs Content - Scrollable */}
            <div className="flex-1 overflow-y-auto px-4 py-3 space-y-2">
              {isLoadingLogs && (!deploymentLogs && !workflowLogs) ? (
                <div className="flex flex-col items-center justify-center h-full text-muted-foreground">
                  <ForwardedIconComponent name="Loader2" className="h-8 w-8 mb-2 animate-spin opacity-50" />
                  <p className="text-sm">Loading deployment logs...</p>
                </div>
              ) : logs.length > 0 ? (
                logs.map((log: any) => (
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
                ))
              ) : (
                <div className="flex flex-col items-center justify-center h-full text-muted-foreground">
                  <ForwardedIconComponent name="FileText" className="h-8 w-8 mb-2 opacity-50" />
                  <p className="text-sm">No deployment logs found</p>
                  <p className="text-xs mt-2 opacity-75">
                    {!deploymentId && !currentFlowId ? "Waiting for deployment..." : 
                     !deploymentId ? "Deployment in progress, logs will appear soon..." :
                     !shouldFetchDeploymentLogs ? "Deployment ID not available yet..." :
                     "Checking for logs..."}
                  </p>
                  {(deploymentLogsError || workflowLogsError) && (
                    <div className="text-xs mt-2 text-destructive space-y-1">
                      <p>Error loading logs:</p>
                      <p>{deploymentLogsError?.message || workflowLogsError?.message}</p>
                      {deploymentLogsError && <p>Deployment logs error: {JSON.stringify(deploymentLogsError)}</p>}
                      {workflowLogsError && <p>Workflow logs error: {JSON.stringify(workflowLogsError)}</p>}
                    </div>
                  )}
                  <div className="text-xs mt-4 p-2 bg-muted rounded">
                    <p>Debug info:</p>
                    <p>Deployment ID: {deploymentId || "None"}</p>
                    <p>Flow ID: {currentFlowId || "None"}</p>
                    <p>Should fetch deployment: {String(shouldFetchDeploymentLogs)}</p>
                    <p>Should fetch workflow: {String(shouldFetchWorkflowLogs)}</p>
                    <p>Deployment logs: {deploymentLogs === undefined ? "undefined" : `${deploymentLogs?.length || 0} items`}</p>
                    <p>Workflow logs: {workflowLogs === undefined ? "undefined" : `${workflowLogs?.length || 0} items`}</p>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Runtime Drawer */}
      {openDrawer === "runtime" && (
        <div
          className={`fixed bottom-0 right-0 z-[100] bg-background border-t border-border shadow-lg ${
            shouldAnimate ? "animate-in slide-in-from-bottom duration-300" : ""
          } ${
            sidebarOpen && sidebarState === "expanded" ? "left-[17.5rem]" : "left-0"
          }`}
          style={{
            transition: "left 0.2s ease-linear",
          }}
        >
          <div className="flex flex-col h-[50vh] max-h-[600px]">
            {/* Header */}
            <div className="flex items-center justify-between px-4 py-3 border-b border-border bg-muted/50">
              <div className="flex items-center gap-2">
                {/* <ForwardedIconComponent name="Terminal" className="h-4 w-4" />
                <h3 className="font-semibold text-sm">Runtime Logs</h3> */}
              <DrawerTabs
                openDrawer={openDrawer}
                setOpenDrawer={setOpenDrawer}
              />
              {isFetchingRuntimeLogs && (
                <ForwardedIconComponent name="Loader2" className="h-3 w-3 animate-spin text-primary" />
              )}
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => handleExpand("runtime")}
                  className="flex items-center justify-center w-6 h-6 rounded-md hover:bg-accent transition-colors"
                  aria-label="Expand runtime logs"
                >
                  <ForwardedIconComponent name="Maximize2" className="h-4 w-4" />
                </button>
                <button
                  onClick={() => setOpenDrawer(null)}
                  className="flex items-center justify-center w-6 h-6 rounded-md hover:bg-accent transition-colors"
                  aria-label="Close runtime logs"
                >
                  <ForwardedIconComponent name="X" className="h-4 w-4" />
                </button>
              </div>
            </div>

            {/* Runtime Logs Content - Scrollable */}
            <div className="flex-1 overflow-y-auto px-4 py-3 space-y-2">
              {isLoadingRuntimeLogs && !runtimeLogsData ? (
                <div className="flex flex-col items-center justify-center h-full text-muted-foreground">
                  <ForwardedIconComponent name="Loader2" className="h-8 w-8 mb-2 animate-spin opacity-50" />
                  <p className="text-sm">Loading runtime logs...</p>
                </div>
              ) : runtimeLogsData && runtimeLogsData.logs && Object.keys(runtimeLogsData.logs).length > 0 ? (
                Object.entries(runtimeLogsData.logs).map(([agentName, containers]) => {
                  if (!containers || typeof containers !== 'object') {
                    return null;
                  }
                  const containersMap = containers as Record<string, Array<{ timestamp: string; line: string; pod: string; container: string }>>;
                  return (
                    <div key={agentName} className="space-y-2">
                      <div className="flex items-center gap-2 text-xs font-semibold text-muted-foreground border-b pb-1">
                        <ForwardedIconComponent name="Server" className="h-3 w-3" />
                        <span>Agent: {agentName}</span>
                      </div>
                      {Object.entries(containersMap).map(([containerName, logs]) => (
                        <div key={containerName} className="space-y-1">
                          {containerName !== "main" && (
                            <div className="text-xs font-medium text-muted-foreground ml-2">
                              Container: {containerName}
                            </div>
                          )}
                          <div className="bg-secondary/50 rounded-md p-2 font-mono text-xs space-y-1 max-h-[200px] overflow-y-auto">
                            {logs && logs.length > 0 ? (
                              logs.map((log, idx) => (
                                <div key={idx} className="border-l-2 border-l-blue-500 pl-2">
                                  <div className="flex items-center gap-2 mb-1">
                                    <span className="text-xs text-muted-foreground">
                                      {new Date(log.timestamp).toLocaleTimeString()}
                                    </span>
                                    <span className="text-xs text-muted-foreground">
                                      {log.pod}
                                    </span>
                                  </div>
                                  <div className="text-xs">{log.line}</div>
                                </div>
                              ))
                            ) : (
                              <div className="text-xs text-muted-foreground">No logs available</div>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  );
                })
              ) : (
                <div className="flex flex-col items-center justify-center h-full text-muted-foreground">
                  <ForwardedIconComponent name="Terminal" className="h-8 w-8 mb-2 opacity-50" />
                  <p className="text-sm">No runtime logs available</p>
                  <p className="text-xs mt-2 opacity-75">
                    {!workflowName || !userId ? "Waiting for deployment..." : "Runtime logs will appear when workflow is running"}
                  </p>
                  {runtimeLogsError && (
                    <div className="text-xs mt-2 text-destructive">
                      Error: {runtimeLogsError instanceof Error ? runtimeLogsError.message : String(runtimeLogsError)}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Expanded Modals */}
      {isModalOpen && modalType === "deployment" && (
        <DeploymentLogsModal
          autoOpen={true}
          onOpenChange={handleCloseModal}
        >
          <div />
        </DeploymentLogsModal>
      )}

      {isModalOpen && modalType === "runtime" && (
        <FlowLogsModal>
          <button style={{ display: "none" }} />
        </FlowLogsModal>
      )}
    </>
  );
}

