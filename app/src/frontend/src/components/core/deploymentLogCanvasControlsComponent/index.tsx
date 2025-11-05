import { Panel } from "@xyflow/react";
import { useEffect, useState } from "react";
import ForwardedIconComponent from "@/components/common/genericIconComponent";
import { Button } from "@/components/ui/button";
import DeploymentLogsModal from "@/modals/deploymentLogsModal";
import { useGetDroqDeploymentByWorkflow } from "@/controllers/API/queries/droq/use-get-droq-deployment";
import { useGetDroqWorkflowStatusQuery } from "@/controllers/API/queries/droq/use-get-droq-workflow-status";
import useFlowsManagerStore from "@/stores/flowsManagerStore";
import useAuthStore from "@/stores/authStore";
import { useDeploymentLogs } from "@/contexts/deploymentLogsContext";

const DeploymentLogCanvasControls = () => {
  const currentFlowId = useFlowsManagerStore((state) => state.currentFlowId);
  const currentFlow = useFlowsManagerStore((state) => state.currentFlow);
  const userData = useAuthStore((state) => state.userData);
  const { shouldOpen, closeModal } = useDeploymentLogs();
  const [isOpen, setIsOpen] = useState(false);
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
      refetchInterval: 3000, // Poll every 3s
    }
  );

  // Auto-open when shouldOpen changes to true
  useEffect(() => {
    if (shouldOpen) {
      setIsOpen(true);
      closeModal(); // Reset the trigger
    }
  }, [shouldOpen, closeModal]);

  // Show button if:
  // 1. Deployment exists in database, OR
  // 2. Workflow status shows deployment is in progress (BUILDING/DEPLOYING)
  const workflowStatus = statusData?.workflow_status;
  const isDeploying = workflowStatus?.state === "BUILDING" || workflowStatus?.state === "DEPLOYING";
  const shouldShow = deploymentData?.exists === true || isDeploying;

  // Only show if deployment exists or is in progress
  if (!shouldShow) {
    return null;
  }

  return (
    <Panel
      data-testid="deployment_logs_canvas_controls"
      className="react-flow__controls !m-2 rounded-md"
      position="bottom-left"
    >
      <DeploymentLogsModal
        autoOpen={isOpen}
        onOpenChange={setIsOpen}
      >
        <Button
          variant="primary"
          size="sm"
          className="flex items-center !gap-1.5"
        >
          <ForwardedIconComponent 
            name="Terminal" 
            className="text-primary" 
          />
          <span className="text-mmd font-normal">&gt;_ Deployment</span>
        </Button>
      </DeploymentLogsModal>
    </Panel>
  );
};

export default DeploymentLogCanvasControls;

