import React from "react";
import ForwardedIconComponent from "@/components/common/genericIconComponent";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { useGetFlowJobStatus } from "@/controllers/API/queries/jobs/use-get-flow-job-status";
import { useCancelJobMutation } from "@/controllers/API/queries/jobs/use-cancel-job";
import useAlertStore from "@/stores/alertStore";
import type { FlowType } from "@/types/flow";
import useDuplicateFlow from "../../hooks/use-handle-duplicate";
import useSelectOptionsChange from "../../hooks/use-select-options-change";

type DropdownComponentProps = {
  flowData: FlowType;
  setOpenDelete: (open: boolean) => void;
  handleExport: () => void;
  handleEdit: () => void;
};

const DropdownComponent = ({
  flowData,
  setOpenDelete,
  handleExport,
  handleEdit,
}: DropdownComponentProps) => {
  const setSuccessData = useAlertStore((state) => state.setSuccessData);
  const setErrorData = useAlertStore((state) => state.setErrorData);
  const { handleDuplicate } = useDuplicateFlow({ flow: flowData });

  // Get workflow job status for this flow
  const { data: jobStatus } = useGetFlowJobStatus(
    flowData.id,
    {
      enabled: !flowData.is_component,
      refetchInterval: (data) => {
        // Poll every 2 seconds if running, otherwise don't poll
        return data?.status === "RUNNING" ? 2000 : false;
      },
    }
  );

  const isRunning = jobStatus?.status === "RUNNING";
  const cancelJob = useCancelJobMutation({
    onSuccess: () => {
      setSuccessData({
        title: "Workflow stopped successfully",
      });
    },
    onError: (error: any) => {
      setErrorData({
        title: "Failed to stop workflow",
        list: [error?.message || "Unknown error"],
      });
    },
  });

  const handleStop = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (jobStatus?.job_id) {
      cancelJob.mutate({ job_id: jobStatus.job_id });
    }
  };

  const duplicateFlow = () => {
    handleDuplicate().then(() =>
      setSuccessData({
        title: `${flowData.is_component ? "Component" : "Flow"} duplicated successfully`,
      }),
    );
  };

  const { handleSelectOptionsChange } = useSelectOptionsChange(
    [flowData.id],
    setErrorData,
    setOpenDelete,
    handleExport,
    duplicateFlow,
    handleEdit,
  );

  return (
    <>
      <DropdownMenuItem
        onClick={(e) => {
          e.stopPropagation();
          handleSelectOptionsChange("edit");
        }}
        className="cursor-pointer"
        data-testid="btn-edit-flow"
      >
        <ForwardedIconComponent
          name="SquarePen"
          aria-hidden="true"
          className="mr-2 h-4 w-4"
        />
        Edit details
      </DropdownMenuItem>
      {isRunning && !flowData.is_component && (
        <DropdownMenuItem
          onClick={handleStop}
          className="cursor-pointer text-destructive"
          data-testid="btn-stop-workflow"
          disabled={cancelJob.isPending}
        >
          <ForwardedIconComponent
            name={cancelJob.isPending ? "Loader2" : "Square"}
            aria-hidden="true"
            className={`mr-2 h-4 w-4 ${cancelJob.isPending ? "animate-spin" : ""}`}
          />
          Stop
        </DropdownMenuItem>
      )}
      <DropdownMenuItem
        onClick={(e) => {
          e.stopPropagation();
          handleSelectOptionsChange("export");
        }}
        className="cursor-pointer"
        data-testid="btn-download-json"
      >
        <ForwardedIconComponent
          name="Download"
          aria-hidden="true"
          className="mr-2 h-4 w-4"
        />
        Export
      </DropdownMenuItem>
      <DropdownMenuItem
        onClick={(e) => {
          e.stopPropagation();
          handleSelectOptionsChange("duplicate");
        }}
        className="cursor-pointer"
        data-testid="btn-duplicate-flow"
      >
        <ForwardedIconComponent
          name="CopyPlus"
          aria-hidden="true"
          className="mr-2 h-4 w-4"
        />
        Duplicate
      </DropdownMenuItem>
      <DropdownMenuItem
        onClick={(e) => {
          e.stopPropagation();
          setOpenDelete(true);
        }}
        className="cursor-pointer text-destructive"
        data-testid="btn_delete_dropdown_menu"
      >
        <ForwardedIconComponent
          name="Trash2"
          aria-hidden="true"
          className="mr-2 h-4 w-4"
        />
        Delete
      </DropdownMenuItem>
    </>
  );
};

export default DropdownComponent;
