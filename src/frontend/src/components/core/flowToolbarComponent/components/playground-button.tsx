import ForwardedIconComponent from "@/components/common/genericIconComponent";
import { PLAYGROUND_BUTTON_NAME } from "@/constants/constants";
import { EventDeliveryType } from "@/constants/enums";
import useFlowStore from "@/stores/flowStore";
import { ENABLE_PUBLISH } from "@/customization/feature-flags";
import { useState } from "react";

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

const PlaygroundButton = ({
  open,
  setOpen,
  canvasOpen,
}: PlaygroundButtonProps) => {
  const buildFlow = useFlowStore((state) => state.buildFlow);
  const [isRunning, setIsRunning] = useState(false);

  const handleRun = async () => {
    if (isRunning) return;
    try {
      setIsRunning(true);
      // Mirror node play behavior: delegate to flowStore.buildFlow
      await buildFlow({
        eventDelivery: EventDeliveryType.STREAMING,
      });
    } finally {
      setIsRunning(false);
    }
  };

  return (
    <div
      onClick={handleRun}
      role="button"
      tabIndex={0}
      data-testid="playground-run-direct"
      className={isRunning ? "opacity-60 pointer-events-none" : ""}
    >
      <ActiveButton />
    </div>
  );
};

export default PlaygroundButton;
