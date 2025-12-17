import ForwardedIconComponent from "@/components/common/genericIconComponent";
import { PLAYGROUND_BUTTON_NAME } from "@/constants/constants";
import { EventDeliveryType } from "@/constants/enums";
import useFlowStore from "@/stores/flowStore";
import { ENABLE_PUBLISH } from "@/customization/feature-flags";
import { useState } from "react";
import { useGetFlowJobStatus } from "@/controllers/API/queries/jobs/use-get-flow-job-status";

interface PlaygroundButtonProps {
  open: boolean; // kept for interface compatibility (unused)
  setOpen: (open: boolean) => void; // kept for interface compatibility (unused)
  canvasOpen: boolean; // kept for interface compatibility (unused)
}

const PlayIcon = () => (
  <ForwardedIconComponent
    name="Play"
    className="h-4 w-4 transition-all"
    strokeWidth={ENABLE_PUBLISH ? 2 : 1.5}
  />
);

const ButtonLabel = () => (
  <span className="hidden md:block">{PLAYGROUND_BUTTON_NAME}</span>
);

const ActiveButton = () => (
  <div
    data-testid="playground-btn-flow-io"
    className="playground-btn-flow-toolbar hover:bg-accent"
  >
    <PlayIcon />
    <ButtonLabel />
  </div>
);

const DisabledButton = () => (
  <div
    className="playground-btn-flow-toolbar cursor-not-allowed text-muted-foreground duration-150"
    data-testid="playground-btn-flow"
  >
    <PlayIcon />
    <ButtonLabel />
  </div>
);

const StopButton = () => (
  <div
    data-testid="playground-stop-btn"
    className="playground-btn-flow-toolbar hover:bg-accent"
  >
    <ForwardedIconComponent
      name="Square"
      className="h-4 w-4 transition-all"
      strokeWidth={ENABLE_PUBLISH ? 2 : 1.5}
    />
    <span className="hidden md:block">Stop</span>
  </div>
);

const PlaygroundButton = ({
  open,
  setOpen,
  canvasOpen,
}: PlaygroundButtonProps) => {
  const buildFlow = useFlowStore((state) => state.buildFlow);
  const stopBuilding = useFlowStore((state) => state.stopBuilding);
  const isBuilding = useFlowStore((state) => state.isBuilding);
  const currentFlow = useFlowStore((state) => state.currentFlow);
  const flowId = currentFlow?.id;

  // Check background job status for full lifecycle management
  const { data: jobStatus } = useGetFlowJobStatus(flowId ?? null, {
    enabled: !!flowId,
    refetchInterval: (data) => {
      // Poll when running or pending, stop when completed/failed/cancelled
      const shouldPoll = data?.status === "RUNNING" || data?.status === "PENDING";
      return shouldPoll ? 2000 : false;
    },
  });
  
  // Lifecycle states
  const isBackgroundJobRunning = jobStatus?.status === "RUNNING";
  const isBackgroundJobPending = jobStatus?.status === "PENDING";
  const isBackgroundJobActive = isBackgroundJobRunning || isBackgroundJobPending;

  const handlePlay = async () => {
    // Prevent play if building or background job is active
    if (isBuilding || isBackgroundJobActive) return;
    // Mirror node play behavior: delegate to flowStore.buildFlow
    await buildFlow({
      eventDelivery: EventDeliveryType.STREAMING,
    });
  };

  const handleStop = () => {
    stopBuilding();
  };

  // Lifecycle Management:
  // 1. If building (playground/test run): Show Stop button (can stop the build)
  // 2. If background job is active: Show Play button DISABLED (can't start test run)
  // 3. Otherwise: Show Play button enabled

  // State 1: Building (playground/test run) - show Stop button
  if (isBuilding) {
    return (
      <div
        onClick={handleStop}
        role="button"
        tabIndex={0}
        data-testid="playground-stop-direct"
        className="cursor-pointer"
      >
        <StopButton />
      </div>
    );
  }

  // State 2: Background job active - show Play button DISABLED
  if (isBackgroundJobActive) {
    return (
      <div
        role="button"
        tabIndex={0}
        data-testid="playground-btn-disabled"
        className="cursor-not-allowed"
        aria-disabled="true"
      >
        <DisabledButton />
      </div>
    );
  }

  // State 3: Idle - show Play button enabled
  return (
    <div
      onClick={handlePlay}
      role="button"
      tabIndex={0}
      data-testid="playground-run-direct"
      className="cursor-pointer"
    >
      <ActiveButton />
    </div>
  );
};

export default PlaygroundButton;
