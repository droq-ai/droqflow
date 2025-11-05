import type { ColDef, ColGroupDef } from "ag-grid-community";
import { keepPreviousData } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import IconComponent from "@/components/common/genericIconComponent";
import PaginatorComponent from "@/components/common/paginatorComponent";
import TableComponent from "@/components/core/parameterRenderComponent/components/tableComponent";
import { useGetTransactionsQuery } from "@/controllers/API/queries/transactions";
import { useGetDroqWorkflowStatusQuery } from "@/controllers/API/queries/droq/use-get-droq-workflow-status";
import { useGetDroqDeploymentByWorkflow } from "@/controllers/API/queries/droq/use-get-droq-deployment";
import useFlowsManagerStore from "@/stores/flowsManagerStore";
import useAuthStore from "@/stores/authStore";
import { convertUTCToLocalTimezone } from "@/utils/utils";
import BaseModal from "../baseModal";
import { Button } from "@/components/ui/button";
import type { DroqWorkflowStatusResponse } from "@/controllers/API/queries/droq/use-get-droq-workflow-status";

export default function FlowLogsModal({
  children,
}: {
  children: React.ReactNode;
}): JSX.Element {
  const currentFlowId = useFlowsManagerStore((state) => state.currentFlowId);
  const currentFlow = useFlowsManagerStore((state) => state.currentFlow);
  const userData = useAuthStore((state) => state.userData);
  const [open, setOpen] = useState(false);
  const [selectedAgent, setSelectedAgent] = useState<string | null>(null);
  const [isStreaming, setIsStreaming] = useState(false);

  const [pageIndex, setPageIndex] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [columns, setColumns] = useState<Array<ColDef | ColGroupDef>>([]);
  const [rows, setRows] = useState<any>([]);
  const [searchParams] = useSearchParams();
  const flowIdFromUrl = searchParams.get("id");

  // Check deployment registry to get actual workflow name
  const { data: deploymentData } = useGetDroqDeploymentByWorkflow(currentFlowId ?? flowIdFromUrl);
  
  // Check if this is a Droq workflow
  // Also check if there's a deployment for this workflow
  const isDroqWorkflow = useMemo(() => {
    // If deployment exists, it's definitely a Droq workflow
    if (deploymentData?.exists) {
      return true;
    }
    
    const flowName = currentFlow?.name || "";
    // Check if flow name starts with "droq-" or has droq-related tags
    return (
      flowName.toLowerCase().startsWith("droq-") ||
      currentFlow?.tags?.some((tag) => tag.toLowerCase().includes("droq")) ||
      currentFlow?.description?.toLowerCase().includes("droq")
    );
  }, [currentFlow, deploymentData]);

  // Extract workflow name from deployment registry first, then fallback to flow name
  // The workflow name should match what's deployed in Kubernetes
  const workflowName = useMemo(() => {
    // Strategy 1: Use workflow_name from deployment registry (most accurate)
    if (deploymentData?.exists && deploymentData.deployment?.workflow_name) {
      return deploymentData.deployment.workflow_name;
    }
    
    if (!isDroqWorkflow || !currentFlow?.name) return "";
    const name = currentFlow.name.trim();
    
    // Strategy 2: Use the flow name as-is (backend uses flow.name directly)
    // The Kubernetes workflow name is typically just the flow.name
    return name;
  }, [currentFlow, isDroqWorkflow, deploymentData]);

  const userId = userData?.id || "";
  
  // Debug: Log workflow name extraction and query status
  useEffect(() => {
    if (isDroqWorkflow && open) {
      console.log("[DroqLogs] Flow name:", currentFlow?.name);
      console.log("[DroqLogs] Flow ID:", currentFlowId ?? flowIdFromUrl);
      console.log("[DroqLogs] Deployment exists:", deploymentData?.exists);
      console.log("[DroqLogs] Deployment data:", deploymentData?.deployment);
      console.log("[DroqLogs] Extracted workflow name:", workflowName);
      console.log("[DroqLogs] User ID:", userId);
      console.log("[DroqLogs] Query enabled:", isDroqWorkflow && open && !!workflowName && !!userId);
    }
  }, [isDroqWorkflow, open, workflowName, userId, currentFlow, deploymentData, currentFlowId, flowIdFromUrl]);

  // Droq workflow status query
  // When streaming is enabled, refetch every 3 seconds
  const {
    data: droqData,
    isLoading: droqLoading,
    refetch: droqRefetch,
    isFetching: isFetchingLogs,
  } = useGetDroqWorkflowStatusQuery(
    {
      workflow_name: workflowName,
      user_id: userId,
      limit: 50,
      since: "5m", // Use shorter time window for streaming to get more recent logs
    },
    {
      enabled: isDroqWorkflow && open && !!workflowName && !!userId,
      refetchInterval: isStreaming ? 3000 : false,
      // Don't keep previous data when streaming - we want fresh logs
      placeholderData: isStreaming ? undefined : keepPreviousData,
    },
  );

  // Regular transactions query
  const { data, isLoading, refetch } = useGetTransactionsQuery({
    id: currentFlowId ?? flowIdFromUrl,
    params: {
      page: pageIndex,
      size: pageSize,
    },
    mode: "union",
  });

  useEffect(() => {
    if (data) {
      const { columns, rows } = data;

      if (data?.rows?.length > 0) {
        data.rows.map((row: any) => {
          row.timestamp = convertUTCToLocalTimezone(row.timestamp);
        });
      }

      setColumns(columns.map((col) => ({ ...col, editable: true })));
      setRows(rows);
    }
  }, [data]);

  useEffect(() => {
    if (open) {
      if (isDroqWorkflow) {
        droqRefetch();
      } else {
        refetch();
      }
    }
  }, [open, isDroqWorkflow]);

  useEffect(() => {
    if (isDroqWorkflow && droqData?.agents && !selectedAgent) {
      // Auto-select first agent if available
      const firstAgent = Object.keys(droqData.agents)[0];
      if (firstAgent) {
        setSelectedAgent(firstAgent);
      }
    }
  }, [droqData, isDroqWorkflow, selectedAgent]);

  const handlePageChange = useCallback((newPageIndex, newPageSize) => {
    setPageIndex(newPageIndex);
    setPageSize(newPageSize);
  }, []);

  // Droq Logs View Component
  const DroqLogsView = ({
    data,
    isLoading,
    selectedAgent,
    onSelectAgent,
    isStreaming,
    onToggleStreaming,
  }: {
    data: DroqWorkflowStatusResponse | undefined;
    isLoading: boolean;
    selectedAgent: string | null;
    onSelectAgent: (agent: string) => void;
    isStreaming: boolean;
    onToggleStreaming: () => void;
  }) => {
    const agents = data?.agents ? Object.keys(data.agents) : [];
    const selectedAgentData = selectedAgent ? data?.agents[selectedAgent] : null;
    const logsContainerRef = useRef<HTMLDivElement>(null);
    const previousLogCountRef = useRef<number>(0);

    // Auto-scroll to bottom when new logs arrive during streaming
    useEffect(() => {
      if (isStreaming && selectedAgentData && logsContainerRef.current) {
        const totalLogs = Object.values(selectedAgentData.logs || {}).reduce(
          (sum, logs) => sum + (logs?.length || 0),
          0,
        );
        
        if (totalLogs > previousLogCountRef.current) {
          // New logs arrived, scroll to bottom
          logsContainerRef.current.scrollTop = logsContainerRef.current.scrollHeight;
          previousLogCountRef.current = totalLogs;
        }
      }
    }, [selectedAgentData, isStreaming]);

    if (isLoading && !data) {
      return (
        <div className="flex h-full w-full items-center justify-center rounded-md border">
          <div className="text-muted-foreground">Loading workflow status...</div>
        </div>
      );
    }

    if (!data || agents.length === 0) {
      return (
        <div className="flex h-full w-full items-center justify-center rounded-md border">
          <div role="alert" className="relative rounded-lg border p-4 bg-background text-foreground w-fit">
            <IconComponent name="AlertCircle" className="h-5 w-5 text-primary" />
            <h5 className="mb-1 font-medium leading-none tracking-tight">No Data Available</h5>
            <div className="text-sm">
              Oops! It seems there's no data to display right now. Please check back later.
            </div>
          </div>
        </div>
      );
    }

    return (
      <div className="flex h-full flex-col gap-2">
        {/* Controls */}
        <div className="flex items-center justify-between gap-2 border-b px-2 pb-2">
          <div className="flex items-center gap-2">
            <span className="text-sm font-medium">Agent:</span>
            <select
              value={selectedAgent || ""}
              onChange={(e) => onSelectAgent(e.target.value)}
              className="rounded-md border bg-background px-2 py-1 text-sm"
            >
              {agents.map((agent) => (
                <option key={agent} value={agent}>
                  {agent}
                </option>
              ))}
            </select>
          </div>
          <Button
            variant={isStreaming ? "default" : "outline"}
            size="sm"
            onClick={onToggleStreaming}
            className="gap-2"
          >
            <IconComponent name={isStreaming ? "Square" : "Play"} className="h-4 w-4" />
            {isStreaming ? "Stop" : "Start"} Stream
          </Button>
        </div>

        {/* Content Area */}
        <div className="flex flex-1 gap-2 overflow-hidden">
          {/* Agent List Sidebar */}
          <div className="w-48 border-r flex flex-col">
            <div className="p-2 text-xs font-semibold text-muted-foreground">
              Agents ({agents.length})
            </div>
            <div className="flex-1 overflow-y-auto">
              <div className="space-y-1 px-2">
                {agents.length === 0 && (
                  <div className="px-2 py-4 text-xs text-muted-foreground text-center">
                    No agents found
                  </div>
                )}
                {agents.map((agent) => {
                  const agentInfo = data.agents[agent];
                  const status = agentInfo?.health?.status || "unknown";
                  const isSelected = agent === selectedAgent;
                  return (
                    <button
                      key={agent}
                      onClick={() => onSelectAgent(agent)}
                      className={`w-full rounded px-2 py-1.5 text-left text-sm transition-colors ${
                        isSelected
                          ? "bg-primary text-primary-foreground"
                          : "hover:bg-muted"
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <span className="truncate">{agent}</span>
                        <span
                          className={`ml-2 h-2 w-2 rounded-full ${
                            status === "healthy"
                              ? "bg-green-500"
                              : status === "unhealthy"
                                ? "bg-red-500"
                                : "bg-gray-500"
                          }`}
                        />
                      </div>
                      {agentInfo?.health?.pods?.[0] && (
                        <div className="mt-1 text-xs opacity-70">
                          Pod: {agentInfo.health.pods[0].phase}
                        </div>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>

          {/* Logs Area */}
          <div className="flex flex-1 flex-col gap-2">
            {selectedAgentData ? (
              <>
                {/* Status Info */}
                <div className="rounded-md border bg-muted/50 p-2">
                  <div className="text-sm font-medium">Status: {selectedAgentData.health.status}</div>
                  {selectedAgentData.health.pods?.map((pod, idx) => (
                    <div key={idx} className="mt-1 text-xs text-muted-foreground">
                      <div>Pod: {pod.name}</div>
                      <div>Phase: {pod.phase} | Ready: {pod.ready ? "Yes" : "No"}</div>
                      <div>Containers: {pod.ready_containers}/{pod.total_containers}</div>
                    </div>
                  ))}
                </div>

                {/* Logs */}
                <div 
                  ref={logsContainerRef}
                  className="flex-1 overflow-y-auto rounded-md border bg-background"
                >
                  <div className="p-2 font-mono text-xs">
                    {isStreaming && (
                      <div className="mb-2 text-xs text-primary font-semibold animate-pulse">
                        🔴 Streaming... (updating every 3 seconds)
                      </div>
                    )}
                    {Object.entries(selectedAgentData.logs || {}).map(([container, logs]) => {
                      if (!logs || logs.length === 0) return null;
                      return (
                        <div key={container} className="mb-4">
                          <div className="mb-2 font-semibold text-primary">Container: {container}</div>
                          <div className="space-y-1">
                            {logs.map((log, idx) => {
                              const timestamp = log.timestamp
                                ? new Date(Number(log.timestamp) / 1_000_000).toLocaleTimeString()
                                : "";
                              // Use timestamp + index as key to help React track new logs
                              const logKey = `${log.timestamp || idx}-${idx}`;
                              return (
                                <div
                                  key={logKey}
                                  className="rounded px-2 py-1 hover:bg-muted/50"
                                >
                                  <span className="text-muted-foreground">[{timestamp}]</span>{" "}
                                  <span className="text-foreground">{log.line}</span>
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      );
                    })}
                    {Object.keys(selectedAgentData.logs || {}).length === 0 ||
                    Object.values(selectedAgentData.logs || {}).every(
                      (logs) => !logs || logs.length === 0,
                    ) ? (
                      <div className="text-muted-foreground">No logs available</div>
                    ) : null}
                  </div>
                </div>
              </>
            ) : (
              <div className="flex h-full items-center justify-center text-muted-foreground">
                Select an agent to view logs
              </div>
            )}
          </div>
        </div>
      </div>
    );
  };

  return (
    <BaseModal open={open} setOpen={setOpen} size="x-large">
      <BaseModal.Trigger asChild>{children}</BaseModal.Trigger>
      <BaseModal.Header description="Inspect component executions.">
        <div className="flex w-full justify-between">
          <div className="flex h-fit w-32 items-center">
            <span className="pr-2">Logs</span>
            <IconComponent name="ScrollText" className="mr-2 h-4 w-4" />
          </div>
          <div className="flex h-fit w-32 items-center"></div>
        </div>
      </BaseModal.Header>
      <BaseModal.Content>
        {isDroqWorkflow ? (
          <DroqLogsView
            data={droqData}
            isLoading={droqLoading}
            selectedAgent={selectedAgent}
            onSelectAgent={setSelectedAgent}
            isStreaming={isStreaming}
            onToggleStreaming={() => setIsStreaming(!isStreaming)}
          />
        ) : (
          <>
            <TableComponent
              key={"Executions"}
              readOnlyEdit
              className="h-max-full h-full w-full"
              pagination={false}
              columnDefs={columns}
              autoSizeStrategy={{ type: "fitGridWidth" }}
              rowData={rows}
              headerHeight={rows.length === 0 ? 0 : undefined}
            ></TableComponent>
            {!isLoading && (data?.pagination.total ?? 0) >= 10 && (
              <div className="flex justify-end px-3 py-4">
                <PaginatorComponent
                  pageIndex={data?.pagination.page ?? 1}
                  pageSize={data?.pagination.size ?? 10}
                  rowsCount={[12, 24, 48, 96]}
                  totalRowsCount={data?.pagination.total ?? 0}
                  paginate={handlePageChange}
                  pages={data?.pagination.pages}
                />
              </div>
            )}
          </>
        )}
      </BaseModal.Content>
    </BaseModal>
  );
}
