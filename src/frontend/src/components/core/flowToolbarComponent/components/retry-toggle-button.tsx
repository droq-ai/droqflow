import { useState, useEffect } from "react";
import ForwardedIconComponent from "@/components/common/genericIconComponent";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import useFlowStore from "@/stores/flowStore";

const RETRY_ENABLED_KEY = "workflow_retry_enabled";

export default function RetryToggleButton() {
  const currentFlow = useFlowStore((state) => state.currentFlow);
  const flowId = currentFlow?.id;
  
  // Load retry_enabled from localStorage (per flow)
  const [retryEnabled, setRetryEnabled] = useState<boolean>(() => {
    if (!flowId) return false;
    const stored = localStorage.getItem(`${RETRY_ENABLED_KEY}_${flowId}`);
    return stored === "true";
  });

  // Update localStorage when retryEnabled changes
  useEffect(() => {
    if (flowId) {
      localStorage.setItem(`${RETRY_ENABLED_KEY}_${flowId}`, String(retryEnabled));
    }
  }, [retryEnabled, flowId]);

  // Reset when flow changes
  useEffect(() => {
    if (flowId) {
      const stored = localStorage.getItem(`${RETRY_ENABLED_KEY}_${flowId}`);
      setRetryEnabled(stored === "true");
    } else {
      setRetryEnabled(false);
    }
  }, [flowId]);

  const handleToggle = (checked: boolean) => {
    setRetryEnabled(checked);
  };

  return (
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <div className="flex items-center gap-2 px-2 py-1 rounded-md hover:bg-accent">
            <ForwardedIconComponent
              name="RotateCw"
              className={`h-4 w-4 ${retryEnabled ? "text-primary" : "text-muted-foreground"}`}
            />
            <Switch
              checked={retryEnabled}
              onCheckedChange={handleToggle}
              className="scale-75"
              data-testid="retry-toggle"
            />
          </div>
        </TooltipTrigger>
        <TooltipContent>
          <p>
            {retryEnabled
              ? "Auto-retry enabled: Workflow will automatically retry on failure"
              : "Auto-retry disabled: Click to enable automatic retry on failure"}
          </p>
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}

// Export function to get retry enabled state for a flow
export function getRetryEnabled(flowId: string | null | undefined): boolean {
  if (!flowId) return false;
  const stored = localStorage.getItem(`${RETRY_ENABLED_KEY}_${flowId}`);
  return stored === "true";
}
