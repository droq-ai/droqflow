import { useEffect, useRef } from "react";
import { useGetRuntimeOutput } from "@/controllers/API/queries/monitor/use-get-runtime-output";
import { useGetFlowJobStatus, type FlowJobStatusResponse } from "@/controllers/API/queries/jobs/use-get-flow-job-status";
import useFlowStore from "@/stores/flowStore";
import { BuildStatus } from "@/constants/enums";

/**
 * Hook to track component execution status for background workflow jobs.
 * Polls runtime output and updates node build statuses based on which components
 * have published data.
 * 
 * NOTE: This hook is specifically for background jobs (Run button).
 * Play button uses streaming events via buildFlow which updates status directly.
 */
export function useBackgroundJobComponentStatus(flowId: string | null) {
  const { data: jobStatus } = useGetFlowJobStatus(flowId ?? null, {
    enabled: !!flowId,
    refetchInterval: (data: FlowJobStatusResponse | undefined) => (data?.status === "RUNNING" ? 2000 : false),
  });

  const isRunning = jobStatus?.status === "RUNNING";
  const runId = jobStatus?.run_id ?? null;
  
  // Check if Play button is building (streaming execution)
  const isBuilding = useFlowStore((state) => state.isBuilding);
  
  // Only poll for background jobs, not for Play button streaming execution
  // Play button uses streaming events which update status directly
  const shouldPoll = isRunning && !isBuilding;

  // Poll runtime output when background job is running (not during Play button streaming)
  const { data: runtimeOutput } = useGetRuntimeOutput(
    flowId,
    runId,
    {
      enabled: shouldPoll && !!runId,
      refetchInterval: shouldPoll ? 2000 : false,
    }
  );

  const updateBuildStatus = useFlowStore((state) => state.updateBuildStatus);
  const nodes = useFlowStore((state) => state.nodes);

  // When background job starts running, immediately mark all nodes as BUILDING
  // This ensures visual feedback shows "running" state like Play button
  // (Play button handles this via streaming events, so skip if building)
  useEffect(() => {
    if (shouldPoll && nodes && nodes.length > 0) {
      const allNodeIds = nodes.map((node) => node.id);
      // Set all nodes to BUILDING to show they're in "running" state
      // This provides the same visual experience as Play button
      allNodeIds.forEach((nodeId) => {
        const currentStatus = useFlowStore.getState().flowBuildStatus[nodeId]?.status;
        // Always set to BUILDING when job starts (unless already BUILT from previous run)
        // This ensures visual "running" feedback is shown
        if (currentStatus !== BuildStatus.BUILT && currentStatus !== BuildStatus.ERROR) {
          updateBuildStatus([nodeId], BuildStatus.BUILDING);
        }
      });
      console.log(`[useBackgroundJobComponentStatus] Set ${allNodeIds.length} nodes to BUILDING status`);
    }
  }, [shouldPoll, nodes, updateBuildStatus]);

  useEffect(() => {
    if (!shouldPoll || !nodes) return;

    // Debug logging
    if (runtimeOutput) {
      console.log("[useBackgroundJobComponentStatus] Runtime output:", {
        outputCount: runtimeOutput.outputs?.length || 0,
        session_id: runtimeOutput.session_id,
        componentIds: runtimeOutput.outputs?.map(o => o.component_id).filter(Boolean) || [],
      });
    }

    if (!runtimeOutput?.outputs) {
      // No runtime output yet - ensure all nodes show BUILDING status
      // This maintains the "running" visual feedback
      const allNodeIds = nodes.map((node) => node.id);
      allNodeIds.forEach((nodeId) => {
        const currentStatus = useFlowStore.getState().flowBuildStatus[nodeId]?.status;
        // Keep nodes in BUILDING state until they publish output
        if (currentStatus !== BuildStatus.BUILT && currentStatus !== BuildStatus.ERROR) {
          updateBuildStatus([nodeId], BuildStatus.BUILDING);
        }
      });
      return;
    }

    // Track which component IDs have published output
    const componentsWithOutput = new Set<string>();
    
    runtimeOutput.outputs.forEach((output) => {
      if (output.component_id) {
        componentsWithOutput.add(output.component_id);
      }
    });

    console.log("[useBackgroundJobComponentStatus] Components with output:", Array.from(componentsWithOutput));

    // Update node statuses based on runtime output
    // component_id from runtime output can match:
    // 1. node.id (the React Flow node ID)
    // 2. node.data.id (the component instance ID)
    // 3. node.data.type (the component type/class name)
    // 4. node.data.node.template.display_name (component display name)
    nodes.forEach((node) => {
      const nodeId = node.id;
      const nodeDataId = node.data?.id;
      const nodeType = node.data?.type;
      const nodeDisplayName = node.data?.node?.template?.display_name;
      const nodeTemplateName = node.data?.node?.template?.name;
      
      // Try multiple matching strategies
      const hasOutput = 
        componentsWithOutput.has(nodeId) ||
        (nodeDataId && componentsWithOutput.has(nodeDataId)) ||
        (nodeType && componentsWithOutput.has(nodeType)) ||
        (nodeDisplayName && componentsWithOutput.has(nodeDisplayName)) ||
        (nodeTemplateName && componentsWithOutput.has(nodeTemplateName)) ||
        // Also check if any component_id contains parts of our identifiers
        Array.from(componentsWithOutput).some((compId) => 
          compId === nodeId || 
          compId === nodeDataId ||
          compId === nodeType ||
          (nodeId && compId.includes(nodeId)) ||
          (nodeDataId && compId.includes(nodeDataId))
        );
      
      if (hasOutput) {
        // Component has published output - mark as built
        const currentStatus = useFlowStore.getState().flowBuildStatus[nodeId]?.status;
        if (currentStatus !== BuildStatus.BUILT) {
          console.log(`[useBackgroundJobComponentStatus] Marking node ${nodeId} (${nodeDisplayName || nodeType || nodeDataId}) as BUILT`);
          updateBuildStatus([nodeId], BuildStatus.BUILT);
        }
      } else if (shouldPoll) {
        // Background job is running but this component hasn't published yet
        // Keep it in BUILDING state to show it's waiting/executing
        // This provides the same visual "running" experience as Play button
        const currentStatus = useFlowStore.getState().flowBuildStatus[nodeId]?.status;
        if (currentStatus !== BuildStatus.BUILT && currentStatus !== BuildStatus.ERROR) {
          // Ensure node shows BUILDING status for visual feedback
          updateBuildStatus([nodeId], BuildStatus.BUILDING);
        }
      }
    });
  }, [runtimeOutput, shouldPoll, nodes, updateBuildStatus]);

  // Track previous run_id to detect new job starts
  const prevRunId = useRef<string | null>(null);
  
  // When a new job starts (new run_id), reset all statuses and set to BUILDING
  useEffect(() => {
    if (isRunning && runId && runId !== prevRunId.current) {
      prevRunId.current = runId;
      // New job started - reset all nodes and set to BUILDING for visual feedback
      if (nodes && nodes.length > 0) {
        const allNodeIds = nodes.map((node) => node.id);
        // Reset all nodes to BUILDING to show "running" state
        allNodeIds.forEach((nodeId) => {
          updateBuildStatus([nodeId], BuildStatus.BUILDING);
        });
        console.log(`[useBackgroundJobComponentStatus] New job started (run_id: ${runId}), set ${allNodeIds.length} nodes to BUILDING`);
      }
    }
  }, [isRunning, runId, nodes, updateBuildStatus]);

  // Reset all node statuses when job completes or fails
  useEffect(() => {
    if (jobStatus?.status === "COMPLETED" || jobStatus?.status === "FAILED") {
      // Final update: mark all nodes that have output as built
      if (runtimeOutput?.outputs && nodes) {
        const componentsWithOutput = new Set<string>();
        runtimeOutput.outputs.forEach((output) => {
          if (output.component_id) {
            componentsWithOutput.add(output.component_id);
          }
        });

        nodes.forEach((node) => {
          const nodeId = node.id;
          const nodeDataId = node.data?.id;
          const nodeType = node.data?.type;
          
          const hasOutput = 
            componentsWithOutput.has(nodeId) ||
            (nodeDataId && componentsWithOutput.has(nodeDataId)) ||
            (nodeType && componentsWithOutput.has(nodeType));
          
          if (hasOutput) {
            updateBuildStatus([nodeId], BuildStatus.BUILT);
          }
        });
      }
      // Reset run_id tracking when job completes
      prevRunId.current = null;
    }
  }, [jobStatus?.status, runtimeOutput, nodes, updateBuildStatus]);
}
